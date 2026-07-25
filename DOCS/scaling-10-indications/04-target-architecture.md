# Target Architecture

> Part of the [Scaling to 10 Indications](README.md) study. Builds on [01-current-architecture.md](01-current-architecture.md), [02-indication-coupling-audit.md](02-indication-coupling-audit.md), and [03-scaling-bottlenecks.md](03-scaling-bottlenecks.md). Followed by [05-indication-onboarding-playbook.md](05-indication-onboarding-playbook.md), [06-capacity-and-cost-plan.md](06-capacity-and-cost-plan.md), and [07-migration-roadmap.md](07-migration-roadmap.md).

## TL;DR

- **Chosen design: "platform-tiered"** — a synthesis, not a pure pick. Base is the **platform** candidate (won 2 of 3 judge panels, highest summed score 223.75 vs evolve 215.25 vs shard 210) because it's the only one of three candidates with a *proactive* contamination check (vocab-collision diff before a pack ships) and a *shadow* quality gate (precision-scored before any client sees output) instead of relying on production to find the next MASH-in-BC leak.
- We grafted six ideas from the losing designs where judges explicitly endorsed them: hybrid file+DB pack persistence (evolve), a queryable `source_tier_budget` depth cap (evolve), per-tier Google-pacing scope sharding (shard), a staged (rename-then-split) celery_worker split (shard), per-indication-group Slack alert routing (shard), and pairing the RAM upgrade with a non-mobile CPU (shard).
- **Indication packs** become the one artifact every indication needs: git-versioned files under `indication_packs/<KEY>/` (source of truth, bind-mounted, no rebuild to edit) synced by one idempotent script into DB tables that give runtime queryability and a `draft → shadow → live` lifecycle.
- The two genuinely hard-coded couplings today — `app/feed_scope.py`'s BC_HRP-only regex cascade and `scripts/bc_config/`'s COPY-baked, init-chain-absent side-channel — both become data, closing the disaster-recovery gap where a fresh `docker compose up` reproduces only the founding MASH/AUD/ALD trio.
- **Stated ceiling, not a promise of 10 at full depth**: this design comfortably reaches indications 5-6 at BC-parity depth; reaching 10 requires most new indications to onboard at `standard`/`longtail` tier (roughly a third of BC_HRP's 678-source depth) unless the business explicitly funds a second Google-egress path.
- Hardware is a **hard prerequisite, not a nice-to-have**: the box is already RAM-negative at ~1.3 effective indications today (celery_worker peak + resident Ollama + one live call ≈ 8.9GB against a hard 8GB WSL2 ceiling) — 32GB+ RAM paired with a desktop-class (non-mobile) CPU must land before indication #5.

## The Chosen Design

### Decision summary

The winning candidate is **platform** (2 of 3 judges ranked it first; highest summed judge score, 223.75 vs evolve's 215.25 vs shard's 210) because it is the only one of the three that answers the question every judge treated as decisive — *"what concrete mechanism stops indication #7 polluting indication #3, and who notices when it fails?"* — with an actual mechanism (a proactive vocab/keyword-collision check at draft→shadow promotion, plus a shadow lifecycle that requires a real precision scorecard before any client sees output) rather than a promise. It is also the only design with explicit LLM-cost governance (`llm_metering` wired everywhere + a hard cap on the previously-ungoverned Opus `.docx` lane, ~82% of projected LLM spend per [03-scaling-bottlenecks.md](03-scaling-bottlenecks.md)).

We adopt platform as the base but graft in six judge-endorsed ideas from `evolve` and `shard` that do not contradict its philosophy:

1. A **hybrid pack-persistence model** — git-versioned bind-mounted files as source of truth, synced by one idempotent apply script into DB tables — instead of platform's original fully DB-resident model, preserving git diffability for hand-tuned calibration data.
2. `therapy_areas.source_tier_budget` as a first-class, queryable soft depth cap defaulting new indications to standard/longtail cadence.
3. **Per-tier Google-News pacing-scope sharding** (`google_hot`/`standard`/`longtail`) to actually push the ~6.3-indication pacing ceiling outward, not just tier depth down to fit under it.
4. The **zero-risk staged celery_worker split** (rename queues under the existing worker first, physically split only after a soak) instead of a one-shot 3-way split.
5. **Per-indication-group Slack channel attribution** for health alerts instead of one shared channel.
6. Pairing the RAM upgrade with a **desktop-class (non-mobile) CPU**.

The result — **platform-tiered** — keeps platform's quality-isolation and cost-governance strengths while adopting evolve's and shard's cheapest, most concretely judge-endorsed risk-reduction and throughput levers.

### Full target architecture

The **registry** (`therapy_areas`, `app/indications.py`, Redis-versioned TTL cache) remains the single source of truth for which indications exist and are enabled — unchanged, because all three candidate designs and all three judges agreed this part already works. Everything that today lives as either hand-written Python (`app/feed_scope.py`'s BC_HRP-only regex cascade, `app/catalyst_extract.py:214`'s `if indication == "BC_HRP"` branch) or an unmanaged file side-channel (`pharma_ci/scripts/bc_config/`, `config/*.opml`, COPY'd into Docker images and absent from the init chain) becomes a versioned **indication pack**.

An indication pack is git-tracked files under `pharma_ci/indication_packs/<KEY>/` as the source of truth, bind-mounted read-only into `api`/`celery_worker_*`/`celery_beat` (`../indication_packs:/app/indication_packs:ro`, the same pattern `../skills` already uses), applied by one idempotent `scripts/apply_indication_pack.py <KEY>` that both an operator can run by hand and that the `docker-compose.yml` init chain loops over every enabled `therapy_areas` row — closing the disaster-recovery gap where a fresh `docker compose up` today reproduces only the founding MASH/AUD/ALD trio (per [02-indication-coupling-audit.md](02-indication-coupling-audit.md)'s config-vocab subsystem finding). That apply script also syncs the file contents into new DB tables (`indication_scope_rules`, `pack_vocab`, `pack_sources`, `indication_packs` registry-pointer/version/status) that give the runtime the queryability and shadow-lifecycle state files alone can't provide.

`app/feed_scope.py` is replaced by `app/scope_rules.py`, a generic engine that reads `indication_scope_rules` and runs the same 5-bank regex cascade (hard-out other-subject, hard-out wrong-subtype, hard-out regulator-boilerplate, in-scope rescue, soft-drop modality/bench/other) for **any** indication with rows, no-op for indications without — BC_HRP's ~200 existing regexes migrate in as data via a shadow-diff-before-cutover pass against `test_feed_scope.py`'s cases (non-negotiable per every candidate design's own risk disclosure). `catalyst_extract.py:214` dispatches through the same engine generically instead of a hardcoded `if indication == "BC_HRP"` branch.

Quality contamination is fought **proactively, not reactively**: `scripts/check_pack_collisions.py` diffs a draft pack's vocab/keyword_rules against every other live pack at draft→shadow promotion (the combinatorial pair-count grows from 6 to 45 at 10 indications — this is the mechanism that catches the next MASH-in-BC leak before it ships, not after). A real shadow lifecycle (`article_feeds.is_shadow`, `feed_gold_label`/`feed_judge_label`/`feed_quality_scorecard` as the promotion gate) runs the full live pipeline invisibly for a default 7 days before a client sees anything. The subject-gate regression test (`tests/test_indications.py`) is rewritten to loop over `get_enabled_keys()` instead of hardcoding the one MASH/BC_HRP pair that already burned the team.

Compute is split **by queue, staged safely**: `celery_worker`'s queue names are pod-scoped (`crawl_<tier>`, `enrich_<tier>`, etc.) first while still consumed by the single existing worker (a routing bug just changes which queue a task lands on — zero availability risk), then physically split into `celery_worker_crawl`/`_pipeline`/`_ctgov` with real `mem_limit`s only after a soak period. `live_worker_interim`/`live_worker_final` are explicitly **out of scope for this split** — they already run on their own dedicated `live_interim`/`live_final` queues with fixed `mem_limit`s (2g + 2500m = 4.5GB) — but they are not RAM-independent of the split above: all of it shares the same physical WSL2/Docker VM ceiling, so the hardware upgrade in the Infra Evolution table below is sized to cover live's fixed reservation *and* the split crawl/pipeline/ctgov pools simultaneously, not either in isolation (see [03-scaling-bottlenecks.md](03-scaling-bottlenecks.md) §8's Live-Events Scaling finding that this RAM contention is already live today, not projected). `crawler/pacing.py` shards the single `'google'` Redis pacing scope into per-tier scopes (`google_hot`/`google_standard`/`google_longtail`) so the Google-News pacing ceiling (~6.3 BC-scale indications under one shared scope, per [03-scaling-bottlenecks.md](03-scaling-bottlenecks.md)) is genuinely pushed outward rather than only worked around via depth tiering — and `therapy_areas.source_tier_budget` makes that depth-tiering discipline a queryable schema field (default `'standard'` cadence for new indications, not `'hot'`) rather than an informal policy.

LLM cost/quality is fully governed: `app/llm_metering.record_llm_usage` is wired into every call site (enrich, translate, catalyst extraction, skill/`.docx` generation, all `classify_json` callers — today only the live-transcription lane records anything, and even that site shows 0 `llm_usage` rows over 30 days, worth confirming is actually reached). The Opus-priced `document`/`.docx` lane gets an explicit daily cap mirroring the catalyst lane's existing 120/day global cap. The live/Gemini transcription lane itself is carried in [06-capacity-and-cost-plan.md](06-capacity-and-cost-plan.md) as an explicitly **unpriced** lane (no Gemini rate-card data exists in the source research) rather than folded into this design's cost-governance dollar figures — "fully governed" here means every lane is *metered*, not that every lane has a verified dollar cap; the Opus cap is the one dollar-denominated cap this design commits to. The skills engine keeps its 4 render engines, adds a load-time validator (every pack's `spec_format` must be a real `_ENGINES` key, every auto-alert skill must have a `skill_routing.ROUTING` entry) that would have caught the shipped `stemline-clinical-data-readouts` defect for free, replaces the `mash-*` `indications:["*"]` branding-leak catch-all with a neutral `skills/default-generic-*` family, and adds a `skill_registry` DB table (slug, engine, indications[], client_id, status, version) plus a scaffold generator to cut per-pack cold-start authoring.

Tenancy (`tenants`, `tenant_indication_grant`, `app/scope_gateway.py`) is activated behind a feature flag with the old hardcoded path kept as fallback, given the risk of regressing Stemline's live BC_HRP delivery mid-migration; a real AdminPanel "Clients" tab administers it.

**What tenancy solves, and what it explicitly does not (two clients on one indication).** `tenant_indication_grant` grants visibility at the **indication** level only — it answers "which indications can this tenant see," not "how do two tenants both granted the same indication get different content." The one piece of this design that partially addresses a *different* dimension of the same question is `skill_registry`'s `client_id` column (in the Indication Pack spec above): because skills are already scoped by both `indications[]` and `client_id`, two clients both granted `BC_HRP` *can* each get their own branded alert family and skill routing today, the same way Stemline's 7 `stemline-*` packs are scoped to BC_HRP alone. **What is still unsolved:** feed-level content segregation — if two competing pharma companies both want BC_HRP coverage but with different competitive lenses (e.g. different tracked-competitor sets, different recipient lists, different `feed_filter_configs`), nothing in this design lets two tenants share one `feed_key`'s `article_feeds` membership while seeing filtered/different subsets of it. This is the same open question the skills-engine subsystem study raised verbatim and it is **not resolved here** — the two most plausible extensions, neither designed or committed to in this synthesis, are (a) a per-tenant view/filter overlay on top of the shared `article_feeds` plane (analogous to `feed_views`' existing per-user "lens" concept, extended to be tenant-scoped), or (b) forking a tenant-specific `feed_key` variant per client on a shared indication (e.g. `BC_HRP__stemline`, `BC_HRP__competitor`), which would multiply the per-indication config surface this whole design tries to avoid duplicating. This is named as an explicit open question, carried into [07-migration-roadmap.md](07-migration-roadmap.md) Phase 7, rather than answered — the source research does not support committing to either option without a real second BC_HRP-competing client to design against.

Infra hygiene closes every named gap: explicit `mem_limit`s on every currently-uncapped service, a TimescaleDB retention policy on `source_crawl_runs` (33% of DB size today, unbounded), the missing GIN index on `article_ai_analysis.content_indications`, deduped `article_feeds`/`user_indication_assignment` indexes, WAL/incremental backup (pgBackRest) replacing nightly-full-`pg_dump`-only, and a staged hardware upgrade (32GB+ RAM paired with a desktop-class, non-mobile CPU, not a RAM-only bump) treated as a **hard planning constraint before indication #5**, not a nice-to-have.

### Third worktree disposition (`pharmaci_live`)

[01-current-architecture.md](01-current-architecture.md) flags a real, incident-causing artifact that no later document in this study ever resolves: a third git worktree/Compose stack (`../pharmapulse-ci-live`, project `pharmaci_live`, `API_PORT=8002`) used during the Live-Events rework, with no launcher script, no entry in `DOCS/Platform-Architecture`, and no coverage in `Backup-Production.ps1`, `Promote-StagingToProduction.ps1`, or `Watch-Production.ps1`. It is the stack that ran a full duplicate ingestion pipeline concurrently with prod and drove the "duplicate live stack ate the box" incident (per operator memory; stopped 2026-07-17). This design makes an explicit disposition decision rather than leaving it unaddressed, as every prior document in this set did:

**Decision: retire it, do not formalize it as a fourth standing environment.** The live-events capture→transcribe→structure→ship pipeline this worktree was built to develop is now merged into `main` (per [01-current-architecture.md](01-current-architecture.md)'s live-events subsystem finding — `live_worker_interim`/`_final` are already first-class prod services). There is no remaining functional reason for a third full-stack copy to exist, and the RAM math throughout this document (already negative at prod-alone scale) has no room for a fourth environment's footprint, even a dormant one that gets accidentally started. Any future live-events feature work that genuinely needs an isolated environment should use the existing **staging** worktree the same way every other feature is tested — not a bespoke third stack outside the documented prod/staging model.

**Action, added to [07-migration-roadmap.md](07-migration-roadmap.md)'s Prerequisites hygiene section:** delete the `../pharmapulse-ci-live` worktree and its Compose project (`docker compose -p pharmaci_live down -v` followed by `git worktree remove`) as part of the pre-Phase-1 hygiene pass, alongside committing the 4 untracked skill packs. If it is still needed for some reason not captured in this study, the fallback is to formalize it explicitly (add a `Start-Live.ps1` launcher, add it to the backup/promote/watchdog scripts, and account for its RAM footprint in the hardware sizing table above) rather than leave it in its current undocumented, unowned state — but retirement is the recommended default given the RAM constraint and the incident history.

### Frontend/UX scaling debt beyond the two named hardcodes

The two hardcodes named elsewhere in this design (`WorkflowsApp.tsx`'s indication checkbox list, `docxExport.ts`'s brand string) are not the full extent of frontend scaling debt at 10 indications. The frontend subsystem study names several more `scale_limits` that this design had not previously carried into the Component-Change Register: **zero URL routing/deep-linking anywhere in `src/`** (no bookmarkable/shareable link to a specific feed or article — every session reload lands on the Brief tab); the **Summarize skill picker becomes unusable at the ~50-70 packs projected at 10 indications** (today's flat, ungrouped tile grid of 13 packs in a 176px scroll box does not group by indication or client, despite `AlertSkill.indications` already being available in the API payload); the **Intelligence workspace's flat segmented-control indication picker overflows past ~10 buttons** with no select/combobox fallback; and **no per-client UI access control exists** despite Phase 7 below activating backend tenancy (`tenants`/`tenant_indication_grant`) — the frontend has no mechanism to actually restrict what a tenant-scoped user sees, so backend entitlement enforcement would not be reflected in the UI without separate frontend work. These are added to the Component-Change Register below (P2, since none block reaching 10 indications functionally — they degrade usability, not correctness) and to [07-migration-roadmap.md](07-migration-roadmap.md) Phase 7.

The two known frontend hardcodes (`src/workflows/WorkflowsApp.tsx`'s `INDICATIONS=['MASH','AUD','ALD']` checkbox list, `src/services/docxExport.ts`'s `ALERT_BRAND='MASH CI Alert'`) are fixed via the same registry-driven `useFeedKeys` hook `SourcesPage.tsx` already uses, and tenant-scoped `brand_config` respectively.

```mermaid
flowchart TB
    subgraph registry["Registry (unchanged, works today)"]
        TA[("therapy_areas<br/>Redis-versioned TTL cache")]
        IND[app/indications.py]
        TA --> IND
    end

    subgraph packs["Indication Pack (new)"]
        FILES["indication_packs/&lt;KEY&gt;/<br/>manifest.yaml, keyword_terms.txt,<br/>assets.json, scope_rules.json,<br/>monitoring_sources.csv, feeds.opml"]
        APPLY["scripts/apply_indication_pack.py<br/>(idempotent, in init chain)"]
        DB[("indication_packs<br/>indication_scope_rules<br/>pack_vocab / pack_sources<br/>skill_registry")]
        FILES -->|"bind-mount, no rebuild"| APPLY
        APPLY -->|sync| DB
    end

    subgraph lifecycle["Onboarding Lifecycle"]
        DRAFT["draft<br/>(registry row + AI starter)"]
        COLLIDE["check_pack_collisions.py<br/>(proactive vocab diff)"]
        SHADOW["shadow<br/>(is_shadow=true, 7d soak,<br/>feed_gold_label scorecard)"]
        LIVE["live<br/>(article_feeds writes,<br/>alerts flip on)"]
        DRAFT --> COLLIDE --> SHADOW -->|"scorecard ≥90%"| LIVE
    end

    subgraph pipeline["Pipeline (staged, tiered)"]
        SCOPE["app/scope_rules.py<br/>(generic, data-driven,<br/>replaces feed_scope.py)"]
        CRAWL["celery_worker_crawl"]
        PIPE["celery_worker_pipeline<br/>(filter/enrich/dispatch)"]
        CTGOV["celery_worker_ctgov"]
        PACING["crawler/pacing.py<br/>google_hot / standard / longtail"]
    end

    subgraph cost["Cost & Quality Governance"]
        METER["llm_metering.record_llm_usage<br/>(every call site)"]
        CAP["Opus/.docx daily cap"]
    end

    IND --> packs
    DB --> lifecycle
    LIVE --> SCOPE
    SCOPE --> pipeline
    CRAWL --> PACING
    pipeline --> METER --> CAP
    pipeline -->|alerts| SKILLS["skills_runtime.py<br/>neutral default-generic-* fallback<br/>skill_registry lifecycle"]
```

## The Indication Pack Spec

A **pack** is the complete definition of one indication and is **hybrid-persisted**: git-versioned files under `pharma_ci/indication_packs/<KEY>/` are the source of truth and the thing an analyst hand-edits/diffs/reviews; a single idempotent command, `python scripts/apply_indication_pack.py <KEY>`, syncs those files into DB tables that give the runtime queryability and shadow-lifecycle state the files alone cannot provide.

### Files (bind-mounted read-only, editable without an image rebuild)

| File | Purpose | Feeds |
|---|---|---|
| `manifest.yaml` | key, label, `ct_gov_query`, `ontology_term_id`, `activity_tier` default, `source_tier_budget`, `trusted_kol_domains`, `guardrail_class`, `pacing_tier` (hot/standard/longtail) | `indication_packs` registry-pointer row |
| `keyword_terms.txt` | content-classification vocab | `pack_vocab` → `therapy_areas.keyword_terms` |
| `assets.json` | per-asset google/pubmed/ct query strings, competitors, aliases | 4 existing generic loaders: `load_keyword_rules_from_assets.py`, `load_query_sources_from_assets.py`, `load_competition_groups_from_assets.py`, `load_entity_aliases_from_assets.py` |
| `trial_acronyms.csv` | pivotal-trial acronym rules | `set_trial_acronyms.py` |
| `monitoring_sources.csv` + `feeds.opml` | listing/query sources + FreshRSS import | `pack_sources` → `sources`/`source_feeds` |
| `scope_rules.json` (optional) | in_scope / out_of_scope / rescue / other_domain regex banks | `indication_scope_rules` (absent = no sub-scope gate, exactly like MASH/AUD/ALD today) |
| `recipients.yaml` | per-feed alert recipients | `FeedRecipient` |

### DB tables (populated FROM the files at apply time, not hand-edited)

| Table | Role |
|---|---|
| `indication_packs` | key, version, `status` [draft\|shadow\|live\|deprecated], manifest JSONB mirror — the admin-UI/API pointer |
| `indication_scope_rules` | rows the generic `app/scope_rules.py` engine reads instead of Python functions |
| `pack_vocab` | synced keyword terms |
| `pack_sources` | synced monitoring sources |
| `skill_registry` | slug, engine, indications[], client_id, status, version — a DB pointer + lifecycle status over the git-versioned `skills/<slug>/` filesystem bundles, which stay files because that authoring workflow is inherently code-and-content |

### Lifecycle: draft → shadow → live

1. **draft** — registry row + AI-drafted starter via `onboarding_generate.py`.
2. **pack curation** — files hand-tuned by an analyst.
3. `apply_indication_pack.py` syncs files → DB.
4. `scripts/check_pack_collisions.py` runs automatically, diffing the new pack's vocab against every other live pack.
5. **shadow** — `article_feeds.is_shadow=true`; full live pipeline runs, zero client-visible output, accumulating a `feed_gold_label`/`feed_judge_label` precision scorecard for a default 7 days.
6. **promote to live** — a single API call gated on the scorecard hitting a precision threshold (default 90% on ≥50-article sample) plus scope-rule/skill validation passing.
7. **live** — `article_feeds` writes and alert delivery flip on.

Editing a live pack's files and re-running the apply script is a data change (seconds), not an image rebuild (minutes) — the same iteration-speed win the `evolve` candidate targeted, now inherited by platform's DB-backed runtime. `apply_indication_pack.py` is looped over every enabled `therapy_areas` row inside `docker-compose.yml`'s init chain, so a fresh box or disaster-recovery restore reproduces every onboarded indication automatically, not just the founding three.

## Component-Change Register

| Component | Change | Priority |
|---|---|---|
| `pharma_ci/app/models/therapy_area.py` + `therapy_areas` | Add `source_tier_budget` (default 200), `pack_path`, version/status mirror | P0 |
| `app/feed_scope.py` → `app/scope_rules.py` | Generic engine reading `indication_scope_rules`; BC_HRP's ~200 regexes migrate via shadow-diff against `test_feed_scope.py` before cutover | P0 |
| `scripts/bc_config/` + `config/*.opml` → `indication_packs/<KEY>/` | Retire COPY-baked side-channel; uniform file shape, bind-mounted, synced by `apply_indication_pack.py` | P0 |
| `docker-compose.yml` init container + volumes | Add `../indication_packs:/app/indication_packs:ro`; loop `apply_indication_pack.py` over every enabled row in init chain | P0 |
| New tables (`indication_packs`, `indication_scope_rules`, `pack_vocab`, `pack_sources`, `skill_registry`, `tenant_indication_grant` activation) | Additive-only, zero prod behavior change until read | P0 |
| `scripts/check_pack_collisions.py` (new) | Diffs a draft pack's vocab against every live pack at draft→shadow promotion | P1 |
| `app/onboarding.py` state machine + `article_feeds` | Insert real `shadow` state (`is_shadow=true`); promotion gated on `feed_gold_label`/`feed_judge_label`/`feed_quality_scorecard` | P1 |
| `tests/test_indications.py` subject-gate test | Rewrite hardcoded MASH-vs-BC_HRP pair to loop over `get_enabled_keys()` | P1 |
| `workers/celery_app.py` + `docker-compose.yml` (staged split) | Stage 1: rename queue names under existing worker. Stage 2 (after soak): physically split into `celery_worker_crawl`/`_pipeline`/`_ctgov` with `mem_limit`s | P0 |
| `workers/crawl_tasks.py` (`dispatch_listing_sources`) | Replace fixed `i*5s` stagger with the already-built `dispatch_crawl_batch` — already overruns its 30-min tick today at 943 sources | P0 |
| `crawler/pacing.py` | Shard single `'google'` scope into `google_hot`/`standard`/`longtail` | P1 |
| `app/llm_metering.py::record_llm_usage` | Wire into every LLM call site (enrich, translate, catalyst extraction, all `classify_json` callers, skill/`.docx`) | P0 |
| `workers/enrich_tasks.py::_maybe_create_realtime_alert` | Add explicit daily cap on the Opus/`.docx` lane, mirroring catalyst's 120/day cap | P0 |
| `app/skills_runtime.py::load_skills()` | Hard-fail on invalid `spec_format` or missing builder (replaces silent-drop/502 behavior) | P0 |
| `skills/mash-*` `indications:["*"]` catch-all | Retire; replace with neutral `skills/default-generic-*` | P0 |
| `scripts/scaffold_skill_pack.py` (new) | Generates new skill pack boilerplate from `<indication_key> <client_slug> <engine>` | P2 |
| `src/services/docxExport.ts` | Parameterize `ALERT_BRAND` by tenant `brand_config` | P0 |
| `src/workflows/WorkflowsApp.tsx` | Replace hardcoded `INDICATIONS` array with registry-driven `useFeedKeys` hook | P0 |
| `tenants` + `tenant_indication_grant` + `app/scope_gateway.py` | Activate behind feature flag, old hardcoded path kept as fallback; new AdminPanel "Clients" tab | P2 |
| DB hygiene (`content_indications` GIN index, `source_crawl_runs` retention, duplicate index cleanup) | Cheap, additive fixes flagged by 2/3 judges as missing from platform's original list | P1 |
| `Backup-Production.ps1` | Supplement with WAL archiving (pgBackRest) | P1 |
| Host hardware + `.wslconfig` | 32GB+ RAM **paired with desktop-class CPU**; WSL2 cap → ~20-24GB | P0 |
| `workers/health_tasks.py` + `scheduling_health()` + new `monitor_feed_health` beat | Wire into hourly beat; route alerts to per-indication-group Slack channels | P1 |
| `scripts/lint_indication_hardcodes.py` | Extend to flag single-key literal comparisons against `therapy_areas.key` | P1 |
| `../pharmapulse-ci-live` worktree + `pharmaci_live` Compose project | Retire (delete worktree + Compose project) as a Phase-0 hygiene action; live-events work now happens in `main`/staging | P0 |
| `src/` — no URL routing/deep-linking anywhere in the SPA | Add a router (no bookmarkable feed/article links today; every reload lands on Brief) | P2 |
| `src/components/NewsInput.tsx` Summarize skill picker | Group the flat skill-tile grid by indication/client using the already-available `AlertSkill.indications` field before pack count reaches the ~50-70 projected at 10 indications | P2 |
| `src/intelligence/IntelligenceApp.tsx` indication segmented control | Replace flat button-per-indication control with a select/combobox before it overflows past ~10 buttons | P2 |
| Frontend tenant-scoped access control | No mechanism exists to restrict what a tenant-scoped user sees in the UI; needed once Phase 7's backend `tenant_indication_grant` activates, or backend entitlement enforcement is invisible in the UI | P2 |

## Quality-Isolation Model

Contamination and cost overrun are fought on six independent, mutually-reinforcing axes so no single mechanism is load-bearing alone:

1. **Sub-scope precision** — the generalized `indication_scope_rules` engine (`app/scope_rules.py`, replacing the BC_HRP-only `feed_scope.py`) gives every indication that needs it — not just BC — an in-scope/out-of-scope/rescue regex cascade as data, calibrated during pack curation and shadow-diff-verified before cutover.
2. **Cross-tag bleed** — `materiality.py`'s subject-gate is kept as-is (it already generalizes cleanly), but its regression test is rewritten to loop over `get_enabled_keys()` instead of hardcoding the one known MASH/BC pair, so new pairs get automatic coverage as indications are added — closing the gap where the original leak's own detection test would not have caught a *different* pair.
3. **Pre-production discovery** (platform's signature contribution, kept intact) — `scripts/check_pack_collisions.py` proactively diffs a draft pack's vocabulary against every live pack's vocabulary at promotion time, and the shadow lifecycle means every new pack accumulates a real precision scorecard against sampled output for 7 days *before* any client sees it or any alert fires — converting the reactive "found it in production" pattern (how the original MASH-in-BC leak was actually caught) into a gate, with the important caveat that the gate's own accuracy is validated on the first 1-2 real promotions before being trusted.
4. **Alert/branding isolation** — the scoped-wins skill router is kept, but its dangerous default (falling through to `mash-*`, a specific client's branded family) is replaced with a neutral `skills/default-generic-*` family, so an indication mid-onboarding never leaks a competitor's branding.
5. **Compute/throughput isolation** (grafted from `shard`) — staged queue-then-container splitting plus per-tier Google pacing scopes mean one indication's crawl burst or pacing-circuit-breaker trip can no longer starve or stall another indication's enrich/dispatch/fetch — a resource-isolation layer that is quality-adjacent even though it is not content-quality-specific.
6. **Cost isolation** — `llm_metering` wired into every call site plus a hard cap on the Opus/`.docx` lane mean no single indication's or client's usage can silently balloon the platform's LLM bill undetected, with per-indication-group Slack alerting (grafted from `shard`) ensuring a starved or over-budget indication is immediately attributable to one owner, not buried in one global signal.

### What this model does NOT solve: human review capacity

None of the six axes above touch the platform's largest actual constraint at 10 indications: every alert this design produces — pack-promotion scorecards, `.docx` skill output, feed-membership changes — is still human-gated by design (no auto-send exists anywhere in the pipeline), and the 7-person review team's throughput does not scale just because contamination, cost, and branding risk are now better governed. Per-reviewer alert load grows ~8.8x at BC-density 10-indication volume with zero headcount plan in any source document (see [03-scaling-bottlenecks.md](03-scaling-bottlenecks.md) §2's "Human review is the hard wall" Blocker and [06-capacity-and-cost-plan.md](06-capacity-and-cost-plan.md)'s "Human review capacity & labor cost" section, which states the load math but explicitly does not invent a labor-cost dollar figure that was never supplied in the source data). This design's shadow-lifecycle precision scorecard (axis 3 above) is the one piece of new machinery that *could* be extended into a reviewer-capacity mechanism — a sustained-precision gate could unlock partial or tiered auto-send for indications that have proven themselves over N consecutive weeks — but that extension is **not designed here**; it is named as the most promising lever, not a committed decision. Whether the business instead grows headcount, caps alert volume per indication, or some mix, is an explicit open decision carried into [07-migration-roadmap.md](07-migration-roadmap.md)'s Phase 9 rather than resolved by this architecture.

## Infra Evolution: Now → 3 → 5 → 10

| Stage | State |
|---|---|
| **NOW** (0-1.3 effective indications, RAM-negative today) | Single 16GB mobile-CPU Windows box, 11 uncapped-mostly Docker services, one `celery_worker` (concurrency=4) serving 6 queues, one shared Google pacing scope, `bc_config` COPY'd into images. |
| **Before indication #5** (hard prerequisite, Phase 1) | 32GB+ RAM paired with a desktop-class non-mobile CPU; WSL2 cap raised to ~20-24GB; explicit `mem_limit`s on every service; `indication_packs/` bind-mounted; `source_crawl_runs` retention policy; WAL backups. |
| **At ~3-5 indications** (Phase 5-6) | `celery_worker`'s queues renamed then physically split into `celery_worker_crawl`/`_pipeline`/`_ctgov`, each mem-limited; Google pacing scope sharded into `google_hot`/`standard`/`longtail`; `therapy_areas.source_tier_budget` defaults new indications to standard tier; per-indication-group Slack channels replace the single global alert channel; shadow lifecycle validated on indication #5 as the real benchmark. |
| **At 6-10 indications** (Phase 7-9) | Tenant/branding layer activated behind a feature flag with fallback; each new indication assigned a `pacing_tier` + depth budget at draft time (standard/longtail by default, not full BC-parity depth, unless explicitly justified and budgeted); per-tier Google pacing utilization monitored to confirm the sharded-scope ceiling isn't being approached. |
| **Beyond 10 / full BC-parity depth for all 10** (explicitly out of scope) | The binding constraints become physical/external (one egress path's aggregate pacing budget even when sharded per-tier, one host's total compute) rather than architectural — the next move would be a genuinely new moving part (additional egress IPs/proxy infrastructure for the Google channel, or splitting crawl compute onto a second host), which is a real engineering project for a solo operator and should be revisited only once indications 5-8 are live and real per-indication depth requirements are measured rather than assumed. |

See [06-capacity-and-cost-plan.md](06-capacity-and-cost-plan.md) for detailed cost projections and [07-migration-roadmap.md](07-migration-roadmap.md) for the phased execution plan.

## Onboarding Flow Under This Design

Indication #N under this synthesis:

1. `POST /therapy-areas` creates the draft row (<1hr, unchanged).
2. `onboarding_generate.py` drafts a starter keyword_rules/competitors/ct_gov_query set via one LLM call, approved via `config_drafts` (~half a day, unchanged).
3. The analyst curates `pharma_ci/indication_packs/<KEY>/` — `assets.json`, `keyword_terms.txt`, `monitoring_sources.csv`, `feeds.opml`, optionally `scope_rules.json`. This remains the dominant, irreducible human-curation cost (BC-grade depth is ~1.5-3 weeks; the pack files give it one consistent shape and templates from prior packs to copy, versus BC_HRP's ad hoc 4-6 week history, but does not eliminate the curation itself). At draft time the pack's `manifest.yaml` sets `pacing_tier` and `source_tier_budget`, defaulting to `'standard'` (not BC's `'hot'` depth) unless explicitly justified.
4. `python scripts/apply_indication_pack.py <KEY>` syncs files into `indication_scope_rules`/`pack_vocab`/`pack_sources` (minutes, idempotent, re-runnable as the pack is iterated — no image rebuild).
5. `scripts/check_pack_collisions.py` runs automatically, diffing the new pack's vocab against every other live pack (minutes) — catches homonym/vocab overlap before the pack ever ships.
6. The pack enters **SHADOW**: the full live pipeline runs (fetch, keyword gate, relevance LLM, scope rules, `tag_indications`) writing to `article_feeds.is_shadow=true` — zero client-visible output — for a default 7 days, accumulating a `feed_gold_label`/`feed_judge_label` precision scorecard.
7. Promotion to live is a single API call gated on the scorecard hitting a precision threshold (default 90% on ≥50 sampled articles) plus scope-rule/skill validation passing.
8. If the indication has its own paying client: `scripts/scaffold_skill_pack.py <slug> --like <nearest-existing-pack>` generates a filled skeleton in minutes; the neutral `skills/default-generic-*` family serves it with zero branding risk in the meantime; content curation of the branded family (corpus, templates) proceeds in parallel.
9. CT.gov/landscape backfill runs automatically via `onboarding_backfill`.

Total elapsed for a BC-grade indication: an estimated ~2-3.5 weeks (the added shadow-soak latency over platform's original 1.5-3 week estimate accounts for the fact that the gate itself is unvalidated on the first 1-2 real onboardings and should not be rushed), down from BC_HRP's actual ~4-6 week July history — the reduction comes from removing image-rebuild cycles, templated packs, a proactive collision check, and a real pre-production quality gate, not from eliminating the inherent human curation cost, which this synthesis does not claim to make disappear. Full playbook: [05-indication-onboarding-playbook.md](05-indication-onboarding-playbook.md).

## Alternatives Considered

Three candidate designs went to a 3-judge panel (weighted scoring across migration_safety 25%, onboarding_cost 20%, quality_isolation 20%, maintainability 15%, infra_llm_cost 15%, frontend_experience 5%).

### Judge weighted-score table

| Design | Judge 1 | Judge 2 | Judge 3 | Sum | Judge 1 rank | Judge 2 rank | Judge 3 rank |
|---|---|---|---|---|---|---|---|
| **platform** | 71.5 | 80.5 | 71.75 | **223.75** | 2nd | 1st | 1st |
| **evolve** | 75.5 | 70.5 | 69.25 | 215.25 | 1st | 3rd | 2nd |
| **shard** | 70.25 | 75.5 | 64.25 | 210.0 | 3rd | 2nd | 3rd |

Final ranking by sum: **platform → evolve → shard**. Two of three individual judge panels also ranked platform first.

### Design 1: "evolve" — evolve, don't replace

**Philosophy**: `therapy_areas` stays the one registry; everything currently code becomes a row or a file under a new `indication_packs/` tree. No new database, no new queue technology, no new deploy mechanism — the two hard-coded pieces (`feed_scope.py`'s regex predicate, the skills engine's hand-authored builders) get generalized using the exact pattern that already works (`materiality.py`'s registry-driven subject-gate). Explicitly states its ceiling: 5-6 BC-density indications comfortably; 10 only if most new indications onboard at thinner depth than BC_HRP.

**Why it lost**: Judges rewarded its minimal new-surface footprint (3 nullable columns, no new tables, smallest blast radius) and its honesty about ceilings — it won Judge 1's individual ranking outright. But it structurally lost on **quality isolation**: no proactive vocab-collision check, no shadow/precision-scorecard gate before a new indication's output reaches a client, and it does not rewrite the subject-gate regression test to loop over the live registry — so the exact MASH-in-BC failure class (one hardcoded pairwise test, reactive discovery) is left unfixed. It also never wires `llm_metering` or caps the ungoverned Opus `.docx` lane (~82% of projected LLM spend) despite its own philosophy being "fix what's already biting" — and it never fixes the `dispatch_listing_sources` stagger that [03-scaling-bottlenecks.md](03-scaling-bottlenecks.md) shows is *already* overrunning its own tick today at 943 sources. Judge 2 and Judge 3 both flagged these as material, judge-defensible gaps that cost it the top spot despite its structural elegance.

**Rejected counter-argument** (from the decision log): platform's 6 new tables + draft→shadow→live state machine is real, self-admitted "8 phases of real engineering surface area" for a solo operator with no platform team, and its shadow/scorecard machinery is itself unvalidated (`feed_gold_label` has 0 rows ever in prod). This is a fair point — it is why platform-tiered explicitly budgets the first 1-2 onboardings to validate the gate itself, and why the hybrid file+DB model (grafted from evolve) keeps most of evolve's low-friction editing experience.

### Design 2: "shard" — isolate compute, not data

**Philosophy**: split the pipeline into 3-4 indication-**pods** (grouped by `activity_tier` + Google-query budget), each a dedicated Celery worker with its own `mem_limit`, queue namespace, and (where the pacing math demands it) its own pacing scope/egress path. Postgres/MinIO/Redis/frontend/API stay single shared instances forever — sharding those would break correctness, not scale it.

**Why it lost**: Shard's one genuinely novel contribution — sharding the Google-News pacing scope per indication-group — is the only mechanism across all three designs that actually attacks the register's named ~6.3-indication hard ceiling rather than working around it via depth tiering; two of three judges explicitly praised this and it is grafted into platform-tiered. Its staged migration technique (rename queues under the existing worker before physically splitting) was also independently praised and grafted. But it lost on maintainability and correctness risk: its own risk list admits an **unresolved cross-pod dedup/entity-resolution race condition** ("must be verified to hold cross-pod, not just cross-task-within-one-worker") that the design surfaces but does not close, and its ops surface (3-4 more compose services, per-pod `mem_limit`s, per-pod Slack channels, a pod-capacity-fit judgment call at every future onboarding) is real, self-admitted toil without platform's compensating quality-gate benefit. Like evolve, it never mentions `llm_metering` wiring or an Opus-lane cost cap — a material omission on the register's #1 named LLM-cost governance gap.

**Rejected counter-argument**: shard's full per-indication-group compute-pod topology (separate `celery_worker_pod_<key>` containers with dedicated egress/proxy per pod) is a legitimate isolation story — a crawl burst on one pod's indications literally cannot starve another pod's enrich/dispatch slots, which is a stronger reliability guarantee than platform-tiered's staged queue split alone provides. Platform-tiered's answer: take shard's cheap, surgical pacing-scope sharding without its heavier full container-topology split, since the register's own compute-throughput analysis recommends a per-*queue* split, not per-*indication* pods, as the right-sized fix.

### Design 3: "platform" (selected, as "platform-tiered")

Covered above. Won on quality-isolation completeness (proactive collision check + shadow gate + self-scaling regression test) and LLM-cost governance (metering wired everywhere + Opus-lane cap) — the two axes the panel weighted most heavily after migration safety. Lost points on maintainability (6 new tables, an 8-phase rollout, a shadow lifecycle requiring recurring operator review) and on migration safety relative to evolve's smaller footprint — which is why platform-tiered grafts evolve's hybrid persistence model and evolve's/shard's cheaper infra levers rather than adopting platform's original fully-DB-resident design verbatim.

## Full Decision Log

| # | Decision | Why | Rejected alternative (with counter-argument) |
|---|---|---|---|
| 1 | Select **platform** as the base architecture over evolve and shard. | 2 of 3 judges ranked platform first; highest summed score (223.75 vs 215.25 vs 210). Only design with a proactive contamination mechanism (collision check + shadow scorecard) and explicit LLM-cost governance — both blocker/major severity in the bottleneck register. | **evolve**, which won Judge 1's individual ranking on minimal new-surface footprint and an honest stated ceiling. Fair counter-argument: platform's 6 new tables + state machine is real, self-admitted "8 phases of real engineering surface area" for a solo operator, and its shadow machinery is itself unvalidated (0 historical rows). |
| 2 | Persist indication packs as a **hybrid** of git-versioned bind-mounted files (source of truth) plus DB tables synced by one idempotent apply script, not platform's original fully-DB-resident model. | Grafted from evolve, independently endorsed by 2 of 3 judges scoring platform: a fully DB-resident model loses git diffability and code-review audit trail for calibration data hand-tuned over weeks; the disaster-recovery gap is better closed by files+apply-script+bind-mount (no image rebuild to edit vocab). | Platform's original fully-DB-resident pack model. Fair counter-argument: DB rows give a uniform admin-UI CRUD surface, real-time queryability with no re-apply step, and version tracking via a column rather than git history spread across a file tree — legitimate for a team with admin tooling. For this solo operator with existing `bc_config` file-editing habits, the hybrid keeps that workflow while still closing the reproducibility gap. |
| 3 | Add `therapy_areas.source_tier_budget` as a first-class, queryable schema field (default `'standard'` tier for new indications) rather than platform's informal ~150-keyword_rules-per-pack risk-list mention. | Grafted from evolve, endorsed by 2 of 3 judges; makes depth-tiering enforceable and auditable, directly bounding both the Google-pacing budget and the crawl-dispatch stagger. | Leaving depth-tiering as an informal convention. Fair counter-argument: a soft cap doesn't stop an analyst from curating a 678-source pack anyway — true, but a queryable field at least makes the deviation visible rather than silent. |
| 4 | Shard the Google-News pacing scope per tier (`google_hot`/`standard`/`longtail`) as an addition to platform, rather than relying solely on source-depth tiering to fit under one shared scope. | Grafted from shard, explicitly endorsed by 2 of 3 judges as "the one mechanism among all three designs that actually attacks the register's named ~6.3-indication hard ceiling rather than working around it." | Shard's full per-indication-group compute-pod topology with dedicated egress/proxy per pod. Fair counter-argument: shard's own risk list admits an unresolved cross-pod dedup/entity-resolution race condition, and its ops surface (3-4 more compose services, per-pod Slack channels, a pod-capacity-fit judgment call every onboarding) is real, self-admitted toil without platform's compensating quality-gate benefit. We take the cheap pacing-scope sharding without the heavier container-topology split. |
| 5 | Stage the celery_worker split as "rename queues under the same worker first, physically split only after a soak" rather than a one-shot 3-way split. | Grafted from shard, endorsed by 2 of 3 judges as the safest incremental migration technique — a routing bug during Stage 1 just changes which (still-drained) queue a task lands on, zero availability risk — versus the same class of change (`use_feed_dispatchers`) that broke ingestion 3 ways when first flipped on in this codebase. | A direct one-shot split (both evolve's and platform's original phase plans). Counter-argument: simpler to reason about and ships the isolation benefit sooner — true, but given the documented precedent of shared-state assumptions breaking silently on a prior concurrency-topology change, the staged approach's near-zero incremental risk outweighs the modest added calendar time. |
| 6 | Keep platform's shadow lifecycle and `check_pack_collisions.py` as the primary quality-isolation mechanism, but explicitly sequence the first 1-2 onboardings to validate the gate itself, not just the pack. | This is the one mechanism among all three designs that converts the MASH-in-BC leak pattern from reactive (found in production) to proactive (found pre-ship); all three judges' quality-contamination scoring specifically rewarded it. | evolve's and shard's purely-reactive posture (generalize the scope gate to data + neutral skill fallback, but no pre-production check). Fair counter-argument: a shadow gate with zero historical validation (`feed_gold_label` has 0 rows in prod, ever) is itself unvalidated machinery and could give false confidence. Accepted risk, mitigated by explicitly budgeting Phase 6 of migration to validate the gate's accuracy against a human-reviewed sample before trusting it blind. |
| 7 | Pair the RAM upgrade (16GB→32GB+) with a desktop-class, non-mobile CPU rather than a RAM-only bump. | Grafted from shard, corroborated by [03-scaling-bottlenecks.md](03-scaling-bottlenecks.md)'s infra-capacity register: the current host CPU (i5-1235U, 2 Performance + 8 Efficiency mobile cores) is itself a soft ceiling independent of RAM, already demonstrated (695% CPU incident under local LLM inference). | RAM-only upgrade (evolve's and platform's original language). Counter-argument: RAM was the more urgent, better-measured constraint (the `.wslconfig`-documented near-miss was a RAM event) — true, but fixing RAM alone at the same hardware-refresh moment leaves a second, already-demonstrated soft ceiling (CPU-bound stealth-Chromium/local-embedding work) unaddressed. |

## Risks

- Scope-rule migration risks silently changing BC_HRP's live feed precision if the shadow-diff parity check is inadequate or skipped — non-negotiable, not a nice-to-have; skipping it repeats the exact class of incident this whole exercise is meant to prevent.
- The shadow-lifecycle quality gate (`feed_gold_label`/`feed_judge_label`/`feed_quality_scorecard`) has never been written to in prod — the first 1-2 pack promotions under the new model are validating the **gate itself**, not just the pack.
- Splitting `celery_worker`, even staged, changes queue-starvation dynamics that are hard to fully predict from static analysis — must be soaked in staging/prod under real load, given the documented ~10-min compose-up init-hang trap that has already caused one prod blip.
- Solo-operator bandwidth: this synthesis still touches prod-critical paths (relevance routing, alert delivery, backups, compute topology) across 8 phases. Sequencing discipline matters more than any single component choice — parallelizing phases risks a partial, inconsistent migration state with no rollback beyond git revert + `pg_restore`.
- Per-tier Google-pacing-scope sharding is necessary but not sufficient by itself to reach 10 BC-density indications — without proxy/multi-egress-IP spend as a follow-on, the ceiling is pushed outward but not eliminated; a cost/coverage tradeoff for the business to make explicitly.
- The hybrid file+DB pack model introduces a two-way-sync failure mode: if the apply script is not re-run after a file edit, or a DB row is edited directly (bypassing the file), the two can drift silently. Needs a drift-detection check (periodic diff or checksum comparison) that none of the three original candidate designs specified.
- Tenant/branding activation touches Stemline's live BC_HRP alert delivery — any regression in `docxExport.ts` parameterization or the tenant-grant cutover risks breaking a paying client's existing deliverable mid-migration; the feature-flagged rollout with the old hardcoded path kept as fallback mitigates but does not eliminate this.
- The 7-day default shadow soak adds real latency to every onboarding; under business pressure to onboard fast, there will be temptation to shortcut the gate exactly when it matters most.
- Skill-family authoring remains partially manual even after the scaffolder: content curation (closed-corpus company profiles, branded templates, house-style calibration) stays a multi-day-to-two-week effort per client family.
- The 16GB→32GB+CPU hardware upgrade is a hard, non-negotiable prerequisite before indication #5 per the infra-capacity register's own math (celery_worker peak + resident Ollama + one active live call already sum to ~8.9GB against a hard 8GB WSL2 ceiling at today's ~1.3 effective indications) — skipping or delaying it makes every other phase in this plan moot regardless of code quality.
- No component of this design solves human-review headcount. Per-reviewer alert load grows ~8.8x with a fixed 7-person team and no auto-send mechanism; this design's shadow-scorecard machinery is the most plausible extension point for a future partial-auto-send policy but that extension is not built here — the operator must make an explicit headcount/auto-send/volume-cap decision before indication #6-8, or review-queue backlog becomes the platform's real bottleneck regardless of how well the pack/scope-rule/cost machinery works. See [06-capacity-and-cost-plan.md](06-capacity-and-cost-plan.md)'s "Human review capacity & labor cost" section — no fully-loaded labor-cost dollar figure exists in any source document, so this risk cannot even be sized in dollars yet.
- **Two clients on the same indication is an unsolved design question, not just an unbuilt feature.** `tenant_indication_grant` grants indication-level visibility only; `skill_registry.client_id` lets two clients get different branded alert families on a shared indication, but nothing in this design segregates feed-level content, recipients, or filter config between them. See the Tenancy section above for the two named-but-uncommitted extension options — this needs a real second client competing on an existing indication before it can be designed properly, not guessed at now.
- The live-events vertical's highlight/exec-summary LLM stages (`s6_highlights`, `s7_exec_summary`) are not wired to indication-pack vocab anywhere in this design — they read raw `feed_key` strings, not `therapy_areas.keyword_terms`. This is a known, unresolved gap (see [03-scaling-bottlenecks.md](03-scaling-bottlenecks.md) §8 "Live-Events Scaling"): as more indications accumulate `bc_config`-grade curation that the live pipeline never inherits, live-shipped artifact quality diverges further from the curated feed. Whether to wire this generalized `app/scope_rules.py`/vocab machinery into the live pipeline, or accept the divergence as a permanent tradeoff for the live vertical, is an open question this architecture does not resolve.

---

See [05-indication-onboarding-playbook.md](05-indication-onboarding-playbook.md) for the operational runbook this architecture enables, [06-capacity-and-cost-plan.md](06-capacity-and-cost-plan.md) for the dollar/RAM/query-budget math behind the infra evolution table above, and [07-migration-roadmap.md](07-migration-roadmap.md) for the full 9-phase execution plan with validation and rollback criteria per phase.

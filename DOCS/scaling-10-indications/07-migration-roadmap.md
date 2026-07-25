# Migration Roadmap

Part of the *Scaling to 10 Indications* study — see [README.md](README.md) for the full doc set. This document sequences the chosen architecture from [04-target-architecture.md](04-target-architecture.md) ("platform-tiered") into a phased, prod-safe rollout. It assumes you've read [02-indication-coupling-audit.md](02-indication-coupling-audit.md) (what's hardcoded today) and [03-scaling-bottlenecks.md](03-scaling-bottlenecks.md) (why it breaks) — this doc doesn't re-derive those findings, it acts on them.

## TL;DR

- **Do the hygiene pass first, this week, before any architecture work**: 4 Stemline skill packs are untracked in git *right now* (verified live via `git status` in this session — `skills/stemline-clinical-data-readouts/`, `-conference-congress/`, `-partnerships-deals/`, `-social-media-alert/`), one of which (`clinical-data-readouts`) is confirmed broken and still offered to users. `bc_config/` itself is already committed and clean — the operator-memory note flagging it as uncommitted is stale.
- **The hardware upgrade (16GB→32GB+ RAM, desktop-class CPU) is a hard blocker before indication #5**, not a nice-to-have — the box is already RAM-negative at today's ~1.3 effective indications (celery_worker peak + resident Ollama + one live call ≈ 8.9GB against a hard 8GB WSL2 ceiling). Every phase below that adds load assumes this ships first.
- **9 phases, front-loaded with additive/reversible changes**: hygiene → hardware/DB hygiene → hybrid pack foundation → scope-rule generalization → LLM cost governance + cheap fixes → staged compute split + pacing sharding → shadow lifecycle + skills hardening → tenant/branding activation → onboard indication #5 as the real benchmark, then #6-10 at tiered depth.
- **~10 quick wins fit in under a day each** and can run in parallel with the phased work starting immediately — wiring the already-correct but never-called `scheduling_health()`, the missing GIN index, index dedup, a retention policy on `source_crawl_runs`, mem_limits, and committing the 4 orphaned skill packs.
- **Full platform buildout (through Phase 7, before onboarding indication #5) sizes to roughly 25-35 operator-days** of hands-on work, calendar-free — soak/shadow windows add elapsed time but not operator effort. Onboarding indication #5 itself (the real curation cost, largely unautomatable) sizes to ~10-15 operator-days on top of that.
- **Every phase has independent standalone value** — this is deliberate. If the project stalls after Phase 2, you still have reproducible disaster recovery for every indication's config. If it stalls after Phase 4, you still have LLM cost visibility that doesn't exist today. Nothing here is "half-built until phase 8."

## Sequencing rationale

The order below is not arbitrary — four rules drove it, in priority order:

1. **Physical constraints before logical ones.** The hardware ceiling (RAM-negative today, per [03-scaling-bottlenecks.md](03-scaling-bottlenecks.md) infra-capacity findings) is scheduled first because no software change fixes it, and every later phase assumes headroom exists to run staging soaks and shadow pipelines without repeating the box's documented starvation incidents.
2. **Additive before destructive.** Every phase through Phase 6 adds new tables, new files, or new config *alongside* the existing hardcoded path, verifies parity, and only then cuts over and deletes the old path. This mirrors the one migration technique all three candidate designs agreed was safest (the judge panel specifically flagged shadow-diff-before-cutover and queue-rename-before-physical-split as the lowest-risk sequencing available).
3. **Cheap and high-value before expensive and speculative.** LLM cost governance (Phase 4) is scheduled before the shadow-lifecycle quality gate (Phase 6) because it's a smaller, better-understood change (wire an existing function into more call sites) fixing a *known, quantified, already-happening* gap (the Opus `.docx` lane is ~82% of projected spend with zero governance today), whereas the shadow gate is genuinely new, unvalidated machinery (the tables it reads from have never held a row in production).
4. **Prove the pipeline on one real indication before scaling it.** Phase 8 (onboard #5) is explicitly a timed benchmark, not a rubber-stamp — the depth budget for indications #6-10 is set from *that* measurement, not from BC_HRP's ~4-6 week historical cost, because the whole point of Phases 1-6 is to make indication #5 cheaper and safer than BC_HRP was.

Phases 0-1 (hygiene, hardware, DB) can start immediately and in parallel. Phases 2-6 are mostly sequential — each builds on state the previous phase created (packs before scope-rule migration; scope-rule migration and LLM governance before touching compute topology; packs before the shadow lifecycle can gate anything). Phase 7 (tenant activation) is independent of the pipeline changes and can run in parallel with Phases 2-6 once Phase 1 is done. Phase 8 (indication #5) cannot start meaningfully until Phases 2, 3, and 6 are live.

```mermaid
flowchart TD
    P0[Phase 0: Hygiene] --> P1[Phase 1: Hardware + DB hygiene]
    P1 --> P2[Phase 2: Hybrid pack foundation]
    P2 --> P3[Phase 3: Scope-rule generalization]
    P3 --> P4[Phase 4: LLM cost governance + cheap fixes]
    P4 --> P5[Phase 5: Staged compute split + pacing sharding]
    P2 --> P6[Phase 6: Shadow lifecycle + skills hardening]
    P5 --> P6
    P1 --> P7[Phase 7: Tenant/branding activation]
    P6 --> P8[Phase 8: Onboard indication #5 — benchmark]
    P7 -.optional parallel.-> P8
    P8 --> P9[Phase 9: Onboard #6-10 at tiered depth]
```

## Prerequisites hygiene (do this week, before Phase 1)

The bottleneck register's config-onboarding analysis flagged an uncommitted-config risk — but it had *moved* since the operator's last memory note. `pharma_ci/scripts/bc_config/` (the BC_HRP data side-channel) is fully committed and clean; that memory note is stale. The live risk, confirmed by running `git status` in this session, is in `skills/`:

```
?? skills/stemline-clinical-data-readouts/
?? skills/stemline-conference-congress/
?? skills/stemline-partnerships-deals/
?? skills/stemline-social-media-alert/
```

These 4 of Stemline's 7 skill packs are untracked right now. Because `skills/` is bind-mounted (`../skills:/app/skills:ro`, verified in `pharma_ci/docker-compose.yml`), they work in the running prod containers today — but they would silently vanish on a fresh clone, a disaster-recovery restore, or a scrubbed publish snapshot. One of them (`stemline-clinical-data-readouts`) is also independently confirmed broken (`spec_format: boxed_readout` is not a key in `skills_runtime._ENGINES`, so it falls back to the `sections` engine while keeping the `boxed` builder's argv contract — every run 502s) and is still offered live in the alert-skill dropdown.

**Hygiene tasks (do before touching anything else):**

| Task | Why now | Size |
|---|---|---|
| `git add` + commit the 4 untracked stemline skill packs | Closes the disaster-recovery gap for Stemline's live BC_HRP alert delivery; costs nothing, no code change | 0.25 day |
| Take a manual pre-migration DB + MinIO snapshot (on top of the existing nightly `Backup-Production.ps1`) | Every phase from here touches prod-critical paths (relevance routing, alert delivery); want a known-good rollback point before Phase 1 starts | 0.25 day |
| Confirm `bc_config/` is committed (it is — verified via `git status`) and document that the operator-memory note is stale | Avoids re-doing work that's already done; prevents a future session from "fixing" something that isn't broken | 0.1 day |
| Disable or gate `stemline-clinical-data-readouts` from the live dropdown until Phase 6 fixes it properly | It 502s on every run today — this is a live user-facing defect, not a scaling risk; cheapest fix is a one-line skip in `skills_runtime.load_skills()` | 0.25 day |
| Retire the undocumented third worktree/Compose stack (`../pharmapulse-ci-live`, project `pharmaci_live`) — `docker compose -p pharmaci_live down -v` then `git worktree remove` | It caused a real resource-starvation incident once (memory: "duplicate live stack ate the box," stopped 2026-07-17) and has no launcher script, no doc coverage, and no place in the RAM math anywhere in this study; see [04-target-architecture.md](04-target-architecture.md)'s "Third worktree disposition" decision — retire, don't formalize | 0.25 day |

**Total: ~1.1 operator-days.** This is not a "phase" in the numbered sense — it's a precondition, and per the outline's own framing, it exists because the bottleneck register flagged it, not because the architecture study introduced a new risk.

## Phase 0 quick wins (do in parallel, no dependencies)

These are pulled directly from `03-scaling-bottlenecks.md`'s bottleneck register as items independently fixable in under a day, with no dependency on the pack/scope-rule/compute-split work below. None of them require the hardware upgrade. Do them opportunistically alongside Phase 1.

| Quick win | What it fixes | Size |
|---|---|---|
| Wire `scheduling_health()` into an hourly beat task | The one piece of code already shaped to scale (O(tiers), not O(indications)) has zero callers today — it's a pull-only admin endpoint (`pharma_ci/app/api/scheduling.py`). Adding one beat-task caller gives real proactive SLA-breach alerting for free. | 0.5 day |
| Add the missing GIN index on `article_ai_analysis.content_indications` | Its sibling `content_indications_proposed` already has one; this one becomes an unindexed array-overlap scan the moment a real `tenant_indication_grant` row exists (Phase 7) | 0.25 day |
| Add a TimescaleDB retention policy to `source_crawl_runs` | Mirrors the existing pattern already used for `llm_usage` (`pharma_ci/scripts/convert_llm_usage_hypertable.py:32`, `add_retention_policy(...)`) — one SQL statement, closes the single biggest unmanaged DB-growth line (33% of DB size today) | 0.25 day |
| Dedupe `article_feeds`' duplicate indexes (`feed_key` x2, `article_id` x2) and `user_indication_assignment`'s triple-indexed columns | Pure write-amplification cleanup, no behavior change | 0.25 day |
| Add explicit `mem_limit` to every currently-uncapped compose service (postgres, redis, celery_worker, celery_beat, api, ollama) | `docker-compose.yml` today caps only the two live workers (2g + 2500m); everything else is uncapped on a box that has already been RAM-starved once. Config-only change, no code. | 0.5 day |
| Pass `therapy_areas.label` instead of the raw registry key into the `enrich()` relevance prompt's `feed_topic` slot | One-line change in `pharma_ci/app/llm.py`; plausible relevance-precision upside, flagged but left unresolved in the underlying research | 0.1 day |
| Extend `pharma_ci/scripts/lint_indication_hardcodes.py`'s `KEYS` tuple to read the live registry and flag single-key literal comparisons | Verified today: `KEYS = ("MASH", "AUD", "ALD")` (line 23) — structurally blind to exactly the pattern that let `feed_scope.py`'s `BC_HRP` branch and `catalyst_extract.py:214`'s `if indication == "BC_HRP":` ship undetected. A same-shape single-key literal will recur for indication #5+ unless this is widened before Phase 3. | 0.5 day |
| Replace `src/workflows/WorkflowsApp.tsx`'s hardcoded `INDICATIONS = ['MASH','AUD','ALD']` checkbox list with the registry-driven `useFeedKeys` hook already used in `src/news/SourcesPage.tsx` | Cheap frontend fix; without it, no digest can be scoped to any indication added after the original three | 0.5 day |
| Parameterize `src/services/docxExport.ts`'s hardcoded `ALERT_BRAND = 'MASH CI Alert'` | Client-side Summarize/So-What exports are mis-branded for every non-MASH indication today, including BC_HRP right now | 0.5 day |
| Switch `Backup-Production.ps1` from nightly-full-`pg_dump`-only toward WAL/incremental capture (or at minimum, script + test a restore drill) | Not fully "under a day" to build WAL archiving properly, but a restore-drill test against the current backup *is* a one-day task and should happen before Phase 2 starts writing new tables | 1 day |

**Total: ~4.5 operator-days**, parallelizable across the same window as Phase 1's hardware lead time (ordering/installing RAM and, ideally, a CPU refresh takes calendar time the operator isn't otherwise blocked on).

---

## The phased migration

Nine phases. Phases 1-9 below map directly to `migration_phases` from the architecture synthesis, renumbered by 1 to avoid colliding with the "Phase 0" hygiene/quick-wins pre-work above (synthesis's own "Phase 0: Hardware + DB hygiene" is Phase 1 here; synthesis's "Phase 7: Onboard indication #5" is Phase 8 here; synthesis's "Phase 8: Onboard indications 6-10" is Phase 9 here). Content is unchanged from the synthesis — only the numbering shifted for document clarity.

### Phase 1 — Hardware + DB hygiene

**Goal.** Close the hard RAM/CPU ceiling and the cheapest unmanaged-growth risks before any application code changes land.

**Scope (files/services touched).** Host RAM 16GB → 32GB+, paired with a desktop-class (non-mobile) CPU — the current i5-1235U is a 2-Performance+8-Efficiency mobile chip and is itself a soft ceiling independent of RAM (it has already hit 695% CPU once under local LLM inference, per the infra-capacity bottleneck findings). Raise the WSL2 `.wslconfig` memory cap to ~20-24GB. Add `mem_limit` to every currently-uncapped `docker-compose.yml` service (overlaps with the Phase 0 quick win — do it once, here, if not already done). Retention policy on `source_crawl_runs`. Missing GIN index on `article_ai_analysis.content_indications`. Dedupe `article_feeds`/`user_indication_assignment` indexes. Switch `Backup-Production.ps1` toward WAL/incremental backup.

**Risk.** Low. Every change here is infra/DB-additive and independently revertible; none touches application logic or the indication-routing hot path.

**Rollback.** Trivial — `mem_limit` and retention-policy changes are config; a `wsl --shutdown` + `.wslconfig` revert undoes the memory-cap change; the hardware itself has no software rollback needed (it's strictly additive capacity).

**Validation gate.** Re-baseline actual container RSS under a real overlapping crawl-burst + live-call load (replacing the current anecdotal 8.9GB estimate with a measured one). Confirm a restore drill against the new backup approach completes within an explicit RTO/RPO target — no such target is set anywhere in this study; see [06-capacity-and-cost-plan.md](06-capacity-and-cost-plan.md)'s "Disaster-recovery targets (RTO/RPO) — open question" section, which names this gap explicitly rather than leaving "acceptable window" undefined, and offers an example starting point (RTO ≤ 4h, RPO ≤ 1h) for the operator to confirm or replace.

**Standalone value if nothing after this ships.** The box stops being RAM-negative at today's indication count. This alone buys headroom for the live-events vertical and the crawl fleet without any architecture change — worth doing even if the rest of this roadmap is deprioritized.

**Size: 2-3 operator-days** hands-on (mem_limits, retention policy, GIN index, index dedup, backup-script changes, RSS re-baseline). Hardware procurement/installation is calendar time, not counted here.

#### Physical machine cutover (new — the hardware upgrade is a new box, not a component swap)

Every prior phrasing of this upgrade in this study ("pair the RAM upgrade with a desktop-class CPU") has to be read literally here: the current production host is a **laptop** (i5-1235U, mobile/BGA CPU, not socketed), so this is not a RAM stick and a CPU purchased for the existing machine — it is standing up an entirely new physical machine and cutting a live, single-box, no-HA production system over to it. This sub-runbook did not exist anywhere in this study before this edit and is added here because Phase 1 cannot be marked complete on "bought the hardware" alone.

| Step | What it involves | Notes |
|---|---|---|
| 1. Procure the new machine | Desktop-class (non-mobile) CPU, 32-64GB RAM, NVMe storage ≥ current box's ~511GB — see [06-capacity-and-cost-plan.md](06-capacity-and-cost-plan.md)'s sourcing note for the ~$800-1,500 estimate (a labeled planning assumption, not a quote) | Calendar time, not operator-days |
| 2. Install Docker Desktop + WSL2 on the new machine | Fresh install, then apply the raised `.wslconfig` memory cap (~20-24GB) from this phase's main scope | Reuses the config decided in this phase, not a new decision |
| 3. Take a final pre-cutover backup on the OLD machine | Full `pg_dump` + MinIO volume tar (existing `Backup-Production.ps1`) plus the manual snapshot from the Prerequisites-hygiene section above, both copied to the new machine before anything is decommissioned | This is the actual rollback point if the cutover fails |
| 4. Restore the three Docker volumes on the new machine | postgres, minio, redis — via the existing `Restore-Production.ps1` flow (which already requires typing the literal word "PRODUCTION" as a safety gate) | Exercises the restore path for real, not just staging — see the DR validation gate added below |
| 5. Reconfigure the Cloudflare Tunnel / DNS | `Start-Public-Server.ps1`'s tunnel setup generates a new tunnel; if a **named** (not quick) tunnel is in use, DNS records need repointing to the new machine's tunnel ID | Not previously named anywhere in this study; the quick-tunnel path additionally emails a new URL via the existing watchdog, which itself needs to be re-armed on the new box |
| 6. Re-establish the three git worktrees | prod (`main`), staging (`staging`), and the disposition-pending `pharmaci_live` (see [04-target-architecture.md](04-target-architecture.md)'s new "Third worktree disposition" note) — there is no git remote, so these need to be copied/cloned from the old machine directly, not pulled from anywhere | Sequence this AFTER Step 3's backup, before decommissioning the old machine |
| 7. Re-arm the scheduled tasks | `Setup-Watchdog.ps1`, `Setup-AutoStart.ps1`, `Setup-Backups.ps1` all register Windows Scheduled Tasks tied to the specific machine — none of this transfers automatically with a volume/file copy | Easy to miss; the box silently loses its self-healing/backup automation if skipped |
| 8. Cut DNS/traffic over and decommission the old machine | Only after Steps 1-7 are verified working end-to-end on the new machine | The old machine should stay available, powered off, as a fallback for at least one full backup cycle |

**Downtime window: not stated anywhere in this study before this edit, and this plan does not invent one.** This is a single-box, no-HA production system with paying-client alert delivery (Stemline/BC_HRP) — the honest position is that Steps 3-8 above cannot be fully parallelized with the box staying live, so some real downtime window applies. Size and schedule it explicitly (e.g. a planned off-hours maintenance window) rather than assuming it away; this roadmap flags the gap rather than fabricating a number.

**Validation gate (added to this phase).** Step 4's volume restore on the new machine IS the disaster-recovery restore drill referenced generically in this phase's original validation gate — treat it as satisfying that gate for real, not as a separate staging-only rehearsal, and confirm it completes within whatever downtime window was set in the step above.

---

### Phase 2 — Hybrid pack model foundation

**Goal.** Give every indication — not just BC_HRP — a uniform, reproducible, bind-mounted config artifact, closing the disaster-recovery gap where a fresh `docker compose up` today reproduces only the founding MASH/AUD/ALD trio.

**Scope (files/services touched).** New file tree `pharma_ci/indication_packs/<KEY>/` (`manifest.yaml`, `keyword_terms.txt`, `assets.json`, `trial_acronyms.csv`, `monitoring_sources.csv`, `feeds.opml`, `scope_rules.json`, `recipients.yaml`). New `scripts/apply_indication_pack.py`, idempotent, callable standalone and looped into the `docker-compose.yml` init chain over every enabled `therapy_areas` row (init chain confirmed today at `pharma_ci/docker-compose.yml` lines ~52-169, currently 112 `python scripts/*.py` invocations with zero `bc_config`-loader calls). New DB tables: `indication_packs`, `pack_vocab`, `pack_sources` (additive — `indication_scope_rules` is created here but left empty until Phase 3). Bind mount `../indication_packs:/app/indication_packs:ro` added to `api`, `celery_worker*`, `celery_beat` (mirroring the existing `../skills:/app/skills:ro` mount confirmed at `pharma_ci/docker-compose.yml:30`). Backfill: extract MASH/AUD/ALD's hardcoded seed-script literals (`seed_listing_sources.py`, `seed_include_keywords.py`, `setup_competition_groups.py`, `seed_keyword_rules.py`, `seed_entity_aliases.py`, `seed_official_api_sources.py`, `import_bookmarks.py`) and BC_HRP's `scripts/bc_config/` into the new pack shape — pure data extraction, zero behavior change.

**Risk.** Low-medium. Pure data migration plus one new idempotent script; the risk is in getting the backfill *complete* (missing a field silently degrades an indication's routing), not in breaking anything live, since the old `bc_config`/seed-script path stays untouched and readable until verified.

**Rollback.** The legacy `scripts/bc_config/` and seed scripts remain on disk, unreferenced by the init chain change only after verification — run both paths side by side during the transition; revert the init-chain edit and bind mount to fall back completely.

**Validation gate.** A full `docker compose down -v && up` on the staging worktree reproduces all 4 indications' config from `indication_packs/` alone, byte-comparable to today's live DB state for `keyword_rules`, `source_feeds`, and `therapy_areas.keyword_terms`.

**Standalone value if nothing after this ships.** This is the single highest-value phase to ship in isolation: a fresh box or a disaster-recovery restore now reproduces every onboarded indication's config, not just the original three. It also cuts the iterate-rebuild-recalibrate loop for any future config tweak from a full `docker compose build` (~10 min, subject to the documented init-hang trap) to a bind-mount edit + script re-run (~seconds) — real, immediate value independent of everything downstream.

**Size: 4-6 operator-days** (script + loader integration, MASH/AUD/ALD + BC_HRP backfill, bind-mount + init-chain wiring, staging parity verification).

---

### Phase 3 — Scope-rule generalization

**Goal.** Replace the BC_HRP-only hand-written sub-scope gate with a generic, data-driven engine, with zero live precision regression on the one feed that already depends on it.

**Scope (files/services touched).** New `pharma_ci/app/scope_rules.py` alongside (not yet replacing) the existing `pharma_ci/app/feed_scope.py` (verified today: `_SCOPE_GATES` dict at line 245, one entry — `{"BC_HRP": bc_hrp_scope_verdict}`). New `scripts/migrate_feed_scope_to_rules.py` to populate the now-live `indication_scope_rules` table with BC_HRP's ~200 existing regexes as data. Run both engines in shadow-diff mode at all 3 call sites (`materiality.content_indications`, `materiality.tag_indications`, `enrich_tasks.py` post-enrich) for a soak window, logging divergence without acting on it. Generalize `pharma_ci/app/catalyst_extract.py:214` (verified today: `if indication == "BC_HRP":`) to call the new engine generically instead of the hardcoded branch.

**Risk.** Medium — this is the riskiest phase in the whole plan, because a bad regex migration could silently change BC_HRP's live feed precision, the exact quality bar that took ~4 weeks of hand-calibration to reach in July. The shadow-diff-before-cutover step is **non-negotiable**, not a nice-to-have.

**Rollback.** Cut over only on an empty diff against `test_feed_scope.py`'s existing 15 cases *and* against the shadow-diff soak on live traffic. Delete `feed_scope.py` only after cutover is verified stable for a full soak window; until then, the old file stays as the fallback with zero code depending on the new path yet.

**Validation gate.** `test_feed_scope.py`'s 15 cases pass byte-identically on the new engine. Shadow-diff shows zero (or fully explained) divergence against live BC_HRP traffic for the soak window before either call-site cutover happens.

**Standalone value if nothing after this ships.** Even without any new indication ever using it, this converts BC_HRP's only hard code-coupled precision mechanism into data — meaning a scope-rule tweak becomes a DB edit through the new `indication_scope_rules` table instead of a Python change + image rebuild, a real operational win for maintaining BC_HRP alone.

**Size: 3-5 operator-days** hands-on (engine + migration script + shadow-diff wiring); soak/monitoring window adds calendar time, not operator-days.

---

### Phase 4 — LLM cost governance + cheap cross-cutting fixes

**Goal.** Close the largest ungoverned-cost gap and the highest-value already-identified defects before adding any new load.

**Scope (files/services touched).** Wire `pharma_ci/app/llm_metering.py::record_llm_usage` into every LLM call site — `enrich_tasks.enrich_article`, `translation.ensure_english`, `catalyst_extract`, `skills_runtime._llm_spec`, and every `classify_json` caller (today it's wired into exactly one call site, live transcription, and the `llm_usage` ledger has 0 rows over 30 days despite being the designed cost record). Add an explicit daily fire-budget cap on the Opus-priced `document`/`.docx` lane (`workers/enrich_tasks.py::_maybe_create_realtime_alert`), mirroring the catalyst lane's existing 120/day global cap. Parameterize `src/services/docxExport.ts` and fix `src/workflows/WorkflowsApp.tsx` (if not already done in Phase 0 quick wins). Extend `scripts/lint_indication_hardcodes.py`'s key coverage (if not already done). Ship `scripts/check_pack_collisions.py` (diffs a draft pack's vocab against every live pack's vocab — the proactive fix for the MASH-in-BC leak pattern). Rewrite the subject-gate regression test in `pharma_ci/tests/test_indications.py` to loop over `app.indications.get_enabled_keys()` instead of hardcoding the one MASH/BC_HRP pair.

**Risk.** Low. Purely additive instrumentation plus independent, narrowly-scoped bug fixes — no shared-state or routing-logic risk.

**Rollback.** Each item is independently revertible; `llm_metering` wiring is additive logging with no read-path dependency yet.

**Validation gate.** `llm_usage` ledger shows real rows across all lanes within 24 hours of deploy. Both frontend fixes verified against a non-MASH (BC_HRP) indication. `check_pack_collisions.py` runs clean against the 4 existing packs (from Phase 2).

**Standalone value if nothing after this ships.** For the first time, there's a real per-lane LLM spend number instead of the current blind spot (the admin `/analytics` cost view today sums only 2 of ~7 LLM lanes). This alone is worth shipping even if nothing else in this roadmap follows — it's the difference between guessing at the ~$530/month projected 10-indication LLM bill and actually measuring it.

**Size: 2-3 operator-days.**

---

### Phase 5 — Staged compute split + pacing sharding

**Goal.** Stop crawl bursts from starving the enrich/dispatch queues (already happening today — the shared 4-slot `celery_worker` pool is estimated at ~84% consumed by crawl alone at current volume), and push the Google News pacing ceiling outward rather than only tiering source depth down to fit under it.

**Scope (files/services touched).** **Stage 5a (near-zero risk):** rename `celery_app.py` task routes to tier-scoped queue names (`crawl_hot`, `enrich_standard`, etc.) while all of them are still consumed by the single existing `celery_worker` service via its `-Q` flag — a routing bug here just changes which (still-drained) queue a task lands on, not whether it runs. **Stage 5b (only after a soak on 5a):** physically split into `celery_worker_crawl` / `celery_worker_pipeline` / `celery_worker_ctgov` compose services, each with an explicit `mem_limit`. In parallel: replace `workers/crawl_tasks.py::dispatch_listing_sources`'s fixed `i*5s`-per-source stagger — confirmed already overrunning its own 30-min tick *today* at 943 sources (~79 min of stagger) — with the already-built-but-unscheduled `dispatch_crawl_batch`. Shard `pharma_ci/crawler/pacing.py`'s single `'google'` Redis pacing scope into per-tier scopes (`google_hot`/`google_standard`/`google_longtail`). Add `therapy_areas.source_tier_budget` and default new indications to `standard` tier, not `hot`.

**Risk.** Medium — this is the same *class* of change (shared-state Celery routing/topology) that broke ingestion three ways the first time `use_feed_dispatchers` was flipped on in this codebase (shared `last_fetch_at` starvation, fork-unsafe psycopg2, UUID-attach crash). The staged approach exists specifically to de-risk this precedent.

**Rollback.** Stage 5a reverts by reverting the queue-name config alone — no data loss, workers still exist. Stage 5b reverts to the single-worker config if the physical split introduces starvation elsewhere; both stages are compose-file-level changes, not schema changes.

**Validation gate.** Stage 5a: confirm task completion rates unchanged (pure routing risk, should be a no-op on throughput). Stage 5b: 1-2 week soak under real prod load, watching the new per-tier `scheduling_health` signal (from Phase 0's quick win) before touching anything else.

**Standalone value if nothing after this ships.** Even Stage 5a alone (queue renaming) sets up clean per-tier observability — you can see crawl vs. enrich vs. ctgov load separately in Flower/logs today, which you cannot today on the single shared pool. The pacing-scope sharding independently buys real headroom against the Google News ceiling for BC_HRP alone, regardless of whether any new indication is ever onboarded.

**Size: 3-4 operator-days** hands-on; the 1-2 week soak between 5a and 5b is calendar time, not operator-days.

---

### Phase 6 — Shadow lifecycle + skills-engine hardening

**Goal.** Give every future indication a pre-production quality gate (closing the reactive-discovery pattern that let the MASH-into-BC leak ship to production undetected), and fix the skills-engine defects already live in prod.

**Scope (files/services touched).** Build a real `shadow` state (`article_feeds.is_shadow` flag) in `pharma_ci/app/onboarding.py`'s state machine, between `backfilling` and `live` — the pack runs the full live pipeline (fetch, keyword gate, relevance LLM, scope rules, `tag_indications`) but writes to the shadow plane, invisible to clients, for a default 7 days. Wire `feed_gold_label`/`feed_judge_label`/`feed_quality_scorecard` (all currently 0 rows in prod, ever) as the promotion gate — a precision threshold (default 90% on ≥50 sampled articles) must be hit before a pack can go live. Add `skills_runtime.load_skills()` a hard-fail validator: any pack whose `spec_format` isn't a real `_ENGINES` key, or whose builder script is missing, is rejected loudly instead of silently offered-then-502'd (this is what would have caught the `stemline-clinical-data-readouts` defect flagged in the hygiene section). Retire the `mash-*` `indications:["*"]` generic catch-all as the scoped-wins fallback; replace with a neutral `skills/default-generic-*` family so an indication mid-onboarding never leaks a competitor client's branding. Ship `scripts/scaffold_skill_pack.py` to cut per-family authoring boilerplate.

**Risk.** Medium — the shadow-gate machinery itself is genuinely unvalidated (the scorecard tables have never held a row in prod), so this phase carries meta-risk: trusting an unproven gate's verdict too early. This is disclosed explicitly, not hidden.

**Rollback.** The shadow state is purely additive (`is_shadow` flag) — a pack that fails promotion just stays in shadow indefinitely, with zero prod exposure; nothing to roll back on a failed gate, only on a bug in the gate itself, which reverts to manual review as the fallback promotion path.

**Validation gate.** The first 1-2 pack promotions under this model are treated as validating the *gate*, not just the pack — track scorecard output against a human-reviewed sample before trusting it as the sole promotion criterion going forward.

**Frontend scaling debt, folded into this phase's scope.** [04-target-architecture.md](04-target-architecture.md)'s Component-Change Register names frontend debt beyond the two hardcodes fixed in Phase 0/4 (`WorkflowsApp.tsx`, `docxExport.ts`): the Summarize skill picker (`src/components/NewsInput.tsx`) is a flat, ungrouped tile grid that becomes unusable at the ~50-70 packs projected for 10 indications despite the API already returning `AlertSkill.indications` to group by — add that grouping here, alongside the skill-registry work already in this phase's scope, since both touch the same skills-engine surface. Size: +1 operator-day, folded into this phase's total below.

**Standalone value if nothing after this ships.** The skills-engine hardening (spec_format validation, neutral fallback family) is valuable on its own, immediately, for BC_HRP's existing 7 packs — it would have caught today's live defect for free and removes today's branding-leak risk regardless of whether any new indication is ever added.

**Size: 6-8 operator-days** hands-on (state machine change, scorecard wiring, skills validator, neutral fallback family, scaffold generator, Summarize skill-picker grouping). The 7-day shadow soak per pack is calendar time on top, not counted here.

---

### Phase 7 — Tenant/branding activation

**Goal.** Enable per-client entitlement and branding without regressing Stemline's live BC_HRP delivery.

**Scope (files/services touched).** Activate `tenants` + `tenant_indication_grant` (both currently 0 rows) behind a feature flag, with the *old hardcoded delivery path kept as fallback* until verified. Build a real `AdminPanel.tsx` "Clients" tab (tenant CRUD, indication grants, user assignment). Extend `app/scope_gateway.py`'s `SCOPE_RULES` coverage to the read paths `test_scope_coverage.py` already enumerates as `DEBT` (unregistered graph/stats reads). **Frontend UI access control, folded into this phase's scope** (per [04-target-architecture.md](04-target-architecture.md)'s Component-Change Register): the backend tenant/entitlement layer activated above has no corresponding frontend enforcement today — a tenant-scoped user's UI does not currently hide indications/feeds they aren't granted, so activating the backend flag alone does not deliver real per-client isolation without matching frontend work. This phase's scope now explicitly includes wiring the frontend to respect `visible_indications`, not just standing up the backend tables. The remaining named frontend debt (no URL routing/deep-linking, the Intelligence workspace's indication-picker overflow past ~10 buttons) is lower priority (P2, usability not correctness) and can be deferred past Phase 7 without blocking tenant activation — tracked in [04-target-architecture.md](04-target-architecture.md)'s Component-Change Register for whenever frontend capacity allows.

**Risk.** Medium-high — this is the one phase that touches a paying client's live delivery path directly. Any regression in `docxExport.ts`'s branding parameterization or the tenant-grant cutover risks breaking Stemline's existing deliverable mid-migration. This is why it's feature-flagged with a kept fallback, not a hard cutover.

**Explicitly out of scope for this phase: two clients on the same indication.** `tenant_indication_grant` grants indication-level visibility only; it does not segregate feed content, recipients, or filter config between two tenants both granted the same indication (e.g. two competing pharma companies both wanting BC_HRP coverage). [04-target-architecture.md](04-target-architecture.md)'s Tenancy section names two possible extensions (a per-tenant filter overlay on `article_feeds`, or forking tenant-specific `feed_key` variants) but commits to neither — this phase activates single-tenant-per-indication entitlement only, and same-indication multi-tenancy is deferred until a real second client on an existing indication forces the design question.

**Rollback.** Flip the feature flag off — the old hardcoded delivery path is an untouched fallback, not deleted code.

**Validation gate.** Stemline's existing BC_HRP alert delivery verified byte-identical (same recipients, same branding, same content) before the flag is ever flipped on for a real tenant grant.

**Standalone value if nothing after this ships.** This phase is genuinely optional for reaching 10 indications on a single-client model — it only matters once a second real client is onboarded. It can be deferred entirely without blocking Phases 1-6 or 8-9, which is why it's drawn as an optional parallel branch in the sequencing diagram above, not a hard dependency.

**Size: 4-5 operator-days** (was 3-4; +1 day for the frontend UI-access-control work folded in above, without which backend tenant activation has no real enforcement visible to users).

---

### Phase 8 — Onboard indication #5 as the real benchmark

**Goal.** Validate the entire new pipeline (pack, scope rules, shadow gate, pacing tier, collision check) end-to-end on a real indication, not a drill — and use the *measured* cost to set the depth budget for indications #6-10, rather than assuming BC_HRP's historical ~4-6 week cost still applies.

**Scope.** Onboard indication #5 entirely through the Phase 2-6 machinery: registry row + AI-drafted starter config (existing `onboarding_generate.py`, unchanged) → analyst curates `indication_packs/<KEY>/` (still the dominant, irreducible human-curation cost) → `apply_indication_pack.py` → `check_pack_collisions.py` → shadow soak (7 days default) → scorecard-gated promotion → live. Assign `pacing_tier: standard` and a conservative `source_tier_budget` by default, not BC_HRP's full "hot" depth, unless explicitly justified.

**Risk.** Low to the rest of the platform (the shadow gate means nothing reaches a client until promoted) — the real risk is process risk: under any pressure to onboard fast, there's a temptation to shortcut the 7-day soak exactly when it matters most.

**Rollback.** Indication stays in draft/shadow indefinitely if the benchmark reveals gate or pack-quality problems; zero live exposure risk either way.

**Validation gate.** Full stopwatch benchmark of every step. Shadow scorecard hits the 90% precision threshold before promotion. Zero unresolved collision flags.

**Standalone value if nothing after this ships.** You get a real, measured onboarding-cost number for the platform-tiered design instead of an estimate — valuable even if the business decides not to pursue indications #6-10 immediately.

**Size: 10-15 operator-days.** This is dominated by manual pack curation (vocab, sources, scope rules if needed) — the same curation labor BC_HRP required, now templated and iteration-fast (no image rebuilds) but not eliminated. Estimated at roughly half of BC_HRP's historical ~20-30 working-day cost, reflecting the removed rebuild cycles, the collision check, and having a real template to copy from — but this is *the number Phase 8 exists to verify*, not to assume.

---

### Phase 9 — Onboard indications #6-10 at tiered depth

**Goal.** Scale to 10 indications without exceeding the Google-pacing/crawl-dispatch physical ceilings identified in [03-scaling-bottlenecks.md](03-scaling-bottlenecks.md).

**Scope.** Each new indication is assigned a `pacing_tier` + `source_tier_budget` at draft time — `standard`/`longtail` by default, full BC-parity `hot` depth only by explicit, budgeted exception. Onboard one at a time through the full Phase 2-6 pipeline. Extend per-indication-group Slack channel routing (from Phase 5's health-alert wiring) as the number of live indications grows, so a starved feed stays attributable to one owner instead of drowning in one global channel.

**Risk.** Low per-indication (each onboards independently through an already-validated pipeline) — the aggregate risk is the Google News pacing ceiling itself: even with per-tier sharding (Phase 5), the register's own math shows ~6.3 BC-scale indications is where a shared scope stops fitting its cadence window. **This design does not eliminate that physical ceiling — it pushes it outward and makes the depth-tiering discipline explicit and queryable.** If the business requires all 10 indications at BC_HRP's full source/rule depth, this roadmap's honest answer is that reaching that requires a follow-on investment (additional egress IPs/proxy infrastructure, or a second compute host) that is explicitly out of scope for this plan and should be sized only once indications #5-8 are live and real per-indication depth requirements are measured.

A second, independent aggregate risk in this phase is **reviewer headcount, not pacing.** Per-reviewer alert load grows ~8.8x by the time all 10 indications are onboarded at BC density (1.4 → 12.1 docx-alerts/reviewer/day; ~6.4 → ~57 pending-review articles/reviewer/day), against a fixed 7-person team with no headcount plan anywhere in this study (see [06-capacity-and-cost-plan.md](06-capacity-and-cost-plan.md)'s "Human review capacity & labor cost" section). **This phase must include an explicit reviewer-capacity checkpoint before onboarding indication #7 or #8** — whichever of the three levers named in 06 (headcount growth, tiered/partial auto-send off the shadow-scorecard, or a per-indication alert-volume cap) the business chooses, it needs to be decided and in place *before* the queue backlog forces the decision under pressure. No dollar figure is attached to this checkpoint here — 06 is explicit that no fully-loaded labor-cost figure exists in the source data, so this is a headcount/process decision, not a budget line, until the operator supplies one.

**Rollback.** Each indication onboards independently — a problem with #8 does not block or roll back #6-7 already live.

**Validation gate.** Per-indication `scheduling_health` + the new feed-volume-anomaly monitor show no starvation. Per-tier Google-pacing scope utilization stays under budget as each new indication is added.

**Standalone value.** Every indication onboarded under this phase is immediately, independently valuable — there is no "finish all 10 to get any benefit" cliff.

**Size: ~5-8 operator-days per indication** (lighter than #5's benchmark because the pipeline is now proven and most new indications default to standard/longtail depth, not BC-parity), **≈ 25-40 operator-days total** for indications #6-10, spread across whatever calendar cadence the business and the single-operator's bandwidth allow.

---

## Total sizing summary

| Phase | Operator-days (hands-on) | Calendar-only overhead |
|---|---|---|
| Prerequisites hygiene | ~1.1 | — |
| Phase 0 quick wins | ~4.5 | — |
| Phase 1 — Hardware + DB hygiene | 2-3 | hardware procurement/install |
| Phase 2 — Hybrid pack foundation | 4-6 | — |
| Phase 3 — Scope-rule generalization | 3-5 | shadow-diff soak |
| Phase 4 — LLM cost governance + cheap fixes | 2-3 | — |
| Phase 5 — Staged compute split + pacing sharding | 3-4 | 1-2wk soak between 5a/5b |
| Phase 6 — Shadow lifecycle + skills hardening | 6-8 | 7-day shadow soak per pack |
| Phase 7 — Tenant/branding activation (optional, parallel) | 4-5 | — |
| **Subtotal through Phase 7 (platform buildout)** | **~25-35** | — |
| Phase 8 — Onboard indication #5 (benchmark) | 10-15 | 7-day shadow soak |
| Phase 9 — Onboard indications #6-10 | ~25-40 | 7-day shadow soak × 5 |

**Platform buildout (ready to onboard) sizes to ~25-35 operator-days.** Reaching all 10 indications at a mix of standard/longtail depth sizes to roughly **60-90 operator-days total** from today, dominated by the per-indication curation labor in Phases 8-9 — which this roadmap deliberately does not claim to eliminate, only to make faster, safer, and measurable. (Note: this total does not include the reviewer-headcount decision named in Phase 9 above, which is a business/hiring lead time separate from operator-days of engineering work.)

## Open items carried forward

These are explicitly *not* resolved by this roadmap and are named risks in the underlying architecture synthesis, repeated here because a migration plan that hides them is worse than one that names them:

- Per-tier Google-pacing-scope sharding (Phase 5) is necessary but not sufficient to reach 10 indications at full BC-parity depth — without follow-on egress/proxy investment, the ceiling is pushed outward, not eliminated. This is a cost/coverage tradeoff for the business to make explicitly.
- The hybrid file+DB pack model (Phase 2) introduces a two-way-sync failure mode: if `apply_indication_pack.py` isn't re-run after a file edit, the file and DB rows can drift silently. No drift-detection check is specified yet — add one (a periodic diff or checksum comparison) before relying on the pack model at scale.
- The shadow-lifecycle gate (Phase 6) is unvalidated machinery on day one — its first 1-2 real promotions are validating the gate itself, not just the indication.
- Skill-family authoring remains partially manual even after the Phase 6 scaffold generator — content curation (closed-corpus company profiles, branded templates) stays a multi-day-to-two-week effort per client family, unchanged in kind.
- Reviewer headcount is not resolved by this roadmap (Phase 9 names it as a checkpoint, not a decision). No fully-loaded labor-cost figure exists in the source data, so the ~8.8x per-reviewer load growth cannot be converted into a dollar line item without the operator supplying a real rate — until then, headcount growth, tiered/partial auto-send, and a per-indication alert-volume cap remain three named-but-uncommitted options.
- Two clients on the same indication (e.g. two competing pharma companies both wanting BC_HRP coverage) is not solved by Phase 7 or anywhere else in this roadmap — `tenant_indication_grant` grants indication-level visibility only, and feed-level content/recipient/filter segregation between same-indication tenants remains an open design question, named but not resolved in [04-target-architecture.md](04-target-architecture.md)'s Tenancy section.
- The live-events vertical's `s6_highlights`/`s7_exec_summary` LLM stages are not wired to indication-pack vocab anywhere in this roadmap (no phase above touches `pharma_ci/app/live/structuring.py`). As more indications accumulate `bc_config`-grade curation, the live pipeline's highlight/exec-summary quality diverges further from the curated feed's precision — named in [03-scaling-bottlenecks.md](03-scaling-bottlenecks.md) §8 and [04-target-architecture.md](04-target-architecture.md)'s Risks, but no phase here proposes fixing it. It is deliberately left as a future decision, not silently dropped.

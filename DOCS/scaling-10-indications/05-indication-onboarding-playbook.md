# Indication Onboarding Playbook

## TL;DR

- Two playbooks, not one: **(A) INTERIM** — onboard the next indication (today, on today's architecture, no migration) — and **(B) TARGET** — onboard under `platform-tiered` (see [04-target-architecture.md](04-target-architecture.md)) once the migration phases in [07-migration-roadmap.md](07-migration-roadmap.md) have landed.
- INTERIM is real today: `pharma_ci/app/onboarding.py` + `pharma_ci/app/api/onboarding.py` + `pharma_ci/app/onboarding_generate.py` get a registry row live with a CT.gov backfill in under a day, no code, no deploy — this part of `DOCS/scaling-plan/ADD-AN-INDICATION.md` was true then and is still true now.
- INTERIM's honest cost is everything *after* that: BC_HRP's own July history (`pharma_ci/scripts/bc_config/`, `pharma_ci/app/feed_scope.py`, 7 Stemline skill packs) took roughly 4-6 calendar weeks to reach production quality, and none of that is captured in `DOCS/scaling-plan/ADD-AN-INDICATION.md`'s procedure.
- TARGET fixes this by making the manual side-channel official (an `indication_packs/<KEY>/` file tree + one apply script), adding a pre-production **shadow** state with a real quality gate before any client sees output, and a proactive vocab-collision check that would have caught the MASH-in-BC leak before it shipped instead of after.
- Client onboarding (a new customer on an *existing* indication) is a genuinely lighter, separate flow in both playbooks — it never touches the registry, the fetch pipeline, or the scope gate; it only touches the skills/alerts layer and (in TARGET) `tenant_indication_grant`.
- Go-live for a new indication is gated by a checklist, not a vibe: registry health checks (`get_enabled_keys`, `trial_indications` counts, `run_scaling_suite`) today; a scored shadow soak (`feed_gold_label`/`feed_judge_label`/`feed_quality_scorecard`, default 90% precision on ≥50 sampled articles over 7 days) under TARGET.

---

## 0. How to read this document

This is the operator-facing "how do I actually add indication #5, #6, ... #10" playbook. It sits between [02-indication-coupling-audit.md](02-indication-coupling-audit.md) (what's hardcoded today and why) and [07-migration-roadmap.md](07-migration-roadmap.md) (the phased build-out that turns INTERIM into TARGET). If you only read one section before onboarding your next indication, read §1.5 (the honest step list) — it is the corrected version of `DOCS/scaling-plan/ADD-AN-INDICATION.md`.

Two audiences, two playbooks:

- **You need an indication live THIS WEEK, on the system as it exists today.** Read Playbook A.
- **You're planning indications #6-10 and can wait for the migration.** Read Playbook B, and track where you are against [07-migration-roadmap.md](07-migration-roadmap.md)'s phases.

Terminology used throughout (see README.md for the full glossary): **indication pack** = the versioned per-indication config bundle (today: the ad hoc `bc_config/` side-channel; under TARGET: the formalized `indication_packs/<KEY>/` tree). **registry** = `therapy_areas` + `pharma_ci/app/indications.py`. **client** = an alert-consuming customer (e.g. Stemline) distinct from indication (e.g. BC_HRP).

---

## 1. Playbook A — INTERIM (onboard the next indication today, no migration)

### 1.1 What still works from `DOCS/scaling-plan/ADD-AN-INDICATION.md`

The June wizard design is real, live, and unchanged in July. All of the following are still accurate and you should still use them:

| Step | Mechanism | Where |
|---|---|---|
| Create draft registry row | `POST /therapy-areas` | `pharma_ci/app/api/therapy_areas.py` |
| Generate starter config | `onboarding_generate.py` — one LLM call drafts synonyms, keyword_rules, CT.gov boolean query, competitors as `config_drafts` rows | `pharma_ci/app/onboarding_generate.py` |
| Review + approve drafts | Per-kind promoters (`competition_groups`, `ct_gov_query`, `filter_config`, `keyword_rules`, `views`, `synonyms`) | `pharma_ci/app/config_drafts.py` |
| Activate | State machine `draft → activating → backfilling → live` | `pharma_ci/app/onboarding.py` |
| Immediate backfill | One bounded `sync_indication(max_results=200)` + `trial_indications` backfill | `pharma_ci/workers/onboarding_tasks.py` |
| Verify | `get_enabled_keys()`, `trial_indications` row counts, `run_scaling_suite` all-green | per `DOCS/scaling-plan/ADD-AN-INDICATION.md` |

This whole sequence is genuinely **< 1 day, no code, no deploy**, exactly as documented. It is also confirmed working end-to-end — PBC ran this path live on staging (80 trials + 24 catalysts backfilled) and flushed 3 latent engine bugs that got fixed.

**What this sequence gets you:** a registry row that is technically `live` — `get_enabled_keys()` returns it, the fetch dispatcher schedules it, CT.gov sync runs against it, and it will render a Home card. What it does **not** get you is a feed anyone would trust: no content-classification vocab depth, no curated source list, no sub-scope precision, no branded alert family. In other words: **live and empty**, not BC_HRP-grade.

### 1.2 What the June doc omits — the real cost of BC_HRP-grade quality

`DOCS/scaling-plan/ADD-AN-INDICATION.md` §5-6 does not mention any of the following, all of which BC_HRP's actual onboarding required and which the platform's own indication-coupling audit confirms are structural, not incidental (see [02-indication-coupling-audit.md](02-indication-coupling-audit.md) for the full list):

1. **Content-classification vocabulary.** `therapy_areas.keyword_terms` is the single most load-bearing per-indication config column — `keyword_terms_for()` returns `()` for any non-seeded indication with `NULL` terms, meaning `content_indications`/`tag_indications`/`is_subject` in `pharma_ci/app/materiality.py` can route **zero** scraped content to the new indication until this is populated. BC_HRP carries 169 curated terms; MASH/AUD/ALD carry 0 (they still ride the code-fallback literals in `pharma_ci/app/indications.py`).
2. **Asset/source/vocab curation as data files.** BC_HRP's real onboarding artifact is `pharma_ci/scripts/bc_config/` — `assets.json` (333 assets × 19 fields, hand-extracted from an analyst's master Excel), `bc_keyword_terms.txt` (169 terms), `bc_trial_acronyms.csv` (74 rows), `bc_monitoring_sources.csv` (673 sources), applied by 7 idempotent loader scripts (`load_keyword_rules_from_assets.py`, `load_query_sources_from_assets.py`, `load_competition_groups_from_assets.py`, `load_entity_aliases_from_assets.py`, `set_feed_keyword_terms.py`, `set_trial_acronyms.py`, `import_sources_csv.py`). Git history shows this took roughly two curation passes over ~16 days (initial onboard through a robustness merge adding +14 assets/74 trial acronyms/+134 vocab terms).
3. **FreshRSS OPML import.** `config/breast_cancer_feeds.opml` (451 feeds) imported by hand via the FreshRSS CLI — external state, not idempotent through the app, re-run on every apply.
4. **Sub-scope precision gate (code, not data).** `pharma_ci/app/feed_scope.py` is a ~267-line hand-written regex module (`bc_hrp_scope_verdict`) hardcoded to BC_HRP only — `_SCOPE_GATES = {"BC_HRP": bc_hrp_scope_verdict}` has exactly one entry. It was calibrated against 718 live feed members, dropping 173 (24% noise). `pharma_ci/app/catalyst_extract.py` has a matching hardcoded `if indication == "BC_HRP":` branch. Any indication needing sub-scope precision (a receptor-status, subtype, or biomarker restriction — exactly the shape most oncology indications take) needs a **new hand-written regex module + a live-data calibration pass**, and every regex tweak requires an image rebuild (`scripts/` and `app/` are baked in via `Dockerfile`'s `COPY . .`, not bind-mounted).
5. **Client-branded skill/alert family.** `pharma_ci/app/onboarding_generate.py` contains zero skill scaffolding. BC_HRP's 7 `stemline-*` packs under `skills/` were authored entirely by hand, forking two new render engines (`blocks` for the News Flash family, `boxed` for Regulatory Approvals) beyond MASH's `sections` engine. As of this writing, 4 of those 7 packs are still git-untracked, and one (`stemline-clinical-data-readouts`) has an invalid `spec_format: boxed_readout` that isn't a key in `skills_runtime._ENGINES` — it loads, is offered in the dropdown, and 502s on every run. This is not a hypothetical risk; it's the live state of the newest onboarding wave.
6. **Scattered per-indication code literals invisible to CI.** `pharma_ci/scripts/lint_indication_hardcodes.py` — the one automated guard meant to catch per-indication code coupling — only scans for literals enumerating 2+ of `MASH`/`AUD`/`ALD`. It is structurally blind to single-key literals, which is exactly the pattern BC_HRP's own couplings use: `app/config.py`'s `oncology_feed_keys = ["BC_HRP"]`, `feed_scope.py`'s `_SCOPE_GATES` entry, `catalyst_extract.py:214`'s branch, `src/workflows/WorkflowsApp.tsx`'s hardcoded `INDICATIONS = ['MASH','AUD','ALD']` checkbox list (BC_HRP cannot be scoped in a workflow digest today), and `src/services/docxExport.ts`'s hardcoded `ALERT_BRAND = 'MASH CI Alert'` (every non-MASH client-side export carries the wrong masthead).
7. **Not reproduced by disaster recovery.** None of the 6 `bc_config` apply scripts appear in `docker-compose.yml`'s 112-script init chain. A fresh `docker compose up` (new box, or a `Restore-Production.ps1` recovery into a clean DB) reproduces MASH/AUD/ALD's baseline automatically, but reproduces **nothing** for BC_HRP unless someone manually re-runs those scripts from memory. This is a live gap, not a future one.

### 1.3 Deltas vs. `DOCS/scaling-plan/ADD-AN-INDICATION.md` — summary table

| ADD-AN-INDICATION.md claims | What's actually true today | Delta |
|---|---|---|
| "No code change and no deploy" | True for steps in §1.1 only | Steps 4-6 above are code + manual data curation + occasional image rebuild |
| CONFIG_TEMPLATE_ENABLED "already flipped true" (per `DOCS/scaling-plan/GO-LIVE-RUNBOOK.md`) | Absent from prod `.env`, no DB override — resolver path is OFF | Config-as-template plane is dormant; BC_HRP bypasses it entirely (`config_template_key = NULL`) |
| Onboarding is registry-row-driven end to end | True only up to "live and empty" | Real BC-grade quality is the `bc_config` side-channel, entirely outside the wizard/`config_drafts` flow (`config_drafts` = 0 rows in prod) |
| Effort ≈ "minutes, review, approve, activate" | True for that scope only | BC-grade production quality took ~4-6 calendar weeks, several of them code |

### 1.4 Effort table — INTERIM, honest numbers

| Step | Automation | Elapsed effort | Blocking on |
|---|---|---|---|
| 1. Registry row + activate + CT.gov backfill | Fully automated (`workers/onboarding_tasks.py::onboarding_backfill`) | < 1 day | Nothing — this is the real "no code, no deploy" claim |
| 2. AI-drafted starter config (`config_drafts`) | Semi-automated (1 LLM call + human approve) | ~0.5 day | Produces a handful of starter `keyword_rules`, not BC's 226-row depth |
| 3. Content vocab + asset roster curation | Manual, no wizard path | 5-10 working days | Analyst has a curated master list (Excel/CSV) to extract from |
| 4. Monitoring sources + FreshRSS OPML | Manual curation + automated load | 3-7 working days | Source list quality; `import_sources_csv.py` itself is generic and idempotent |
| 5. Sub-scope gate authoring + calibration | Manual code, no generic mechanism | 3-7 working days | Only needed if the indication has a real sub-scope (subtype/biomarker/receptor restriction) |
| 6. Client-branded skill/alert family | Manual, zero generator coverage | 5-10+ working days per family | Only needed if a paying client wants house-branded alerts |
| 7. Scattered hardcoded-literal touch-points | Manual, ~8 files, none covered by the lint guard | 0.5-1 day | Easy to forget one — see §1.2 item 6 |
| 8. Image rebuild(s) to persist config | 1-3+ rebuild cycles (overlaps 3-7) | — | `docker compose build`, subject to the documented ~10-min init-hang trap |

**Minimum-viable ("live but empty", steps 1-2 only): < 1 day.** **BC_HRP-grade production quality (steps 1-8): ~20-30 working days / 4-6 calendar weeks** — this is not a projection, it is what BC_HRP actually cost, cross-checked against git history. Roughly 3-5% of that total is automated by the registry + wizard; the rest is manual curation or manual code.

### 1.5 Honest interim step list (use this instead of ADD-AN-INDICATION.md §5-6)

1. Create the draft registry row and run the AI-draft wizard (§1.1). **Effort: < 1 day. Output: live and empty.**
2. Decide up front whether this indication needs sub-scope precision (a receptor/subtype/biomarker restriction). If yes, budget 3-7 days for a hand-written `feed_scope.py`-style module and its live-data calibration pass — you cannot skip this and expect BC-grade precision.
3. Curate `keyword_terms` (content-classification vocab) and get it into `therapy_areas.keyword_terms` via `set_feed_keyword_terms.py` **before** declaring the feed usable — an indication with `NULL` keyword_terms is invisible to scraped-content routing.
4. Curate a source list + FreshRSS OPML, apply via `import_sources_csv.py` + manual FreshRSS CLI import.
5. If a paying client wants house-branded alerts: budget 5-10+ days per skill family, and manually verify `spec_format` is a real key in `skills_runtime._ENGINES` before shipping (nothing else checks this today).
6. Manually touch the ~8 scattered hardcoded-literal files (§1.2 item 6) — there is no checklist enforcement for this in CI today, so track it by hand.
7. Manually re-run the `bc_config`-equivalent apply scripts after any prod restore or fresh deploy — nothing does this for you.
8. Verify via `get_enabled_keys()`, `trial_indications` counts, and `run_scaling_suite` (unchanged from the June doc).

This is the real cost model to plan against for indication #5 if you cannot wait for the TARGET migration.

---

## 2. Playbook B — TARGET (onboard under `platform-tiered`)

This playbook assumes [07-migration-roadmap.md](07-migration-roadmap.md) Phases 2-6 have landed (hybrid pack model = Phase 2, `app/scope_rules.py` = Phase 3, `check_pack_collisions.py` = Phase 4, the shadow lifecycle = Phase 6). See [04-target-architecture.md](04-target-architecture.md) for the full component map. The registry mechanics (§1.1 above) are **unchanged** under TARGET — the wizard still creates the draft row and runs the AI-draft pass. What changes is everything downstream of "live and empty."

### 2.1 What a "pack" is under TARGET

A pack is git-versioned files under `pharma_ci/indication_packs/<KEY>/` (source of truth, bind-mounted read-only — no image rebuild to edit), synced by one idempotent command into DB tables that give the runtime queryability and shadow-lifecycle state. Full file-by-file breakdown (`manifest.yaml`, `keyword_terms.txt`, `assets.json`, `trial_acronyms.csv` → `set_trial_acronyms.py`, `monitoring_sources.csv`+`feeds.opml`, `scope_rules.json`, `recipients.yaml`) and the DB tables they sync into (`indication_packs`, `indication_scope_rules`, `pack_vocab`, `pack_sources`, `skill_registry`) live in [04-target-architecture.md](04-target-architecture.md)'s "The Indication Pack Spec" section — not repeated here to avoid the two copies drifting out of sync.

Command: `python scripts/apply_indication_pack.py <KEY>` — idempotent, safe to re-run, and looped over every enabled `therapy_areas` row inside `docker-compose.yml`'s init chain, so a fresh box or a disaster-recovery restore reproduces **every** onboarded indication, not just the founding three (closing the §1.2 item 7 gap permanently).

Editing a live pack's files and re-running the apply script is a **data change (seconds)**, not an image rebuild (minutes) — this is the single biggest step-5-equivalent improvement over INTERIM: sub-scope calibration under TARGET is a `scope_rules.json` edit + apply-script rerun, not a Python edit + `docker compose build`.

### 2.2 Step-by-step onboarding flow under TARGET

| Step | Mechanism | Effort | Automation level |
|---|---|---|---|
| 1. Draft registry row | `POST /therapy-areas` (unchanged) | < 1 hr | Automated |
| 2. AI-drafted starter config | `onboarding_generate.py` + `config_drafts` approve (unchanged) | ~0.5 day | Semi-automated |
| 3. Curate `indication_packs/<KEY>/` files | Analyst-authored, templated from the nearest prior pack | 1.5-3 weeks (dominant, irreducible cost) | Manual, but templated — no longer a cold start |
| 4. `apply_indication_pack.py <KEY>` | Syncs files → `indication_scope_rules`/`pack_vocab`/`pack_sources` | Minutes, re-runnable | Automated |
| 5. `check_pack_collisions.py` | Diffs new pack's vocab against every other live pack | Minutes | Automated — **new**, proactive |
| 6. Shadow (`article_feeds.is_shadow=true`) | Full live pipeline runs, zero client-visible output, 7-day default soak, accumulates a `feed_gold_label`/`feed_judge_label` scorecard | 7 days elapsed, ~0 analyst hours | Automated |
| 7. Promote to live | Single API call gated on scorecard ≥ 90% precision on ≥ 50 sampled articles + scope-rule/skill validation | Minutes | Automated, gated |
| 8. (Optional) Client skill family | `scripts/scaffold_skill_pack.py <slug> --like <nearest-pack>` generates a filled skeleton in minutes; branded content curation proceeds in parallel with step 3 | Minutes to scaffold, days-to-2wk to brand/curate | Scaffolded, content still manual |
| 9. CT.gov/landscape backfill | Automatic via `onboarding_backfill` (unchanged) | Automatic | Automated |

**Total elapsed: ~2-3.5 weeks** for a BC-grade indication, down from BC_HRP's actual ~4-6 week history. The reduction comes from removing image-rebuild cycles, templated packs, a proactive collision check, and a real pre-production quality gate — **not** from eliminating the inherent human-curation cost (step 3), which this playbook does not claim disappears. The added latency over the platform synthesis's original 1.5-3 week estimate (bringing it to 2-3.5 weeks) accounts for the shadow-soak default and the fact that the gate itself needs its own validation on the first 1-2 real onboardings (see §3.3).

### 2.3 Why this is faster and safer than INTERIM, concretely

- **Sub-scope calibration:** INTERIM step 5 (§1.4) is a hand-written Python module + image rebuild per iteration (~10 min/cycle). TARGET is a `scope_rules.json` edit + `apply_indication_pack.py` rerun (~seconds/cycle) — the same iteration-speed win, generalized to any indication.
- **Cross-indication contamination:** INTERIM has no proactive check — the MASH-in-BC leak was discovered in production. TARGET's `check_pack_collisions.py` runs automatically at draft→shadow promotion, diffing the new pack's vocabulary against every other live pack's vocabulary **before** it ships. At 10 indications the pairwise collision surface grows from 6 pairs (today, 4 indications) to 45 pairs (`C(10,2)`) — this is the mechanism that has to exist before that surface gets that large.
- **Branding leak during the onboarding gap:** INTERIM's `skills_for()` scoped-wins fallback serves the Boehringer-branded `mash-*` family to any indication without its own house family — a real cross-client branding leak during the weeks between "registry live" and "skill family shipped." TARGET replaces this catch-all with a neutral `skills/default-generic-*` family.
- **Quality proof before client exposure:** INTERIM has no gate — a new indication's first alerts go straight to production. TARGET's shadow state runs the full pipeline invisibly for 7 days and requires a scored precision threshold before any `article_feeds` write or alert delivery happens.

---

## 3. Per-indication QA / go-live gate checklist

This checklist applies to **any** indication going live, INTERIM or TARGET — treat it as the minimum bar regardless of which playbook you're following.

### 3.1 Quality fixtures (must pass before promoting to live)

- [ ] `get_enabled_keys()` returns the new key and it round-trips through the Redis-versioned cache within ~1s of a registry mutation.
- [ ] `therapy_areas.keyword_terms` is non-empty — verify with a manual `content_indications()` scan against a sample of 10-20 known-relevant articles.
- [ ] `keyword_rules` count for the feed is non-trivial (BC_HRP's calibrated depth is 226 rows; a bare-minimum indication should have at least the AI-drafted starter set, ~5-10 rows, reviewed).
- [ ] If the indication needs sub-scope precision: the scope gate (`feed_scope.py` module under INTERIM, `scope_rules.json` under TARGET) has been calibrated against a live sample of at least ~50-100 real feed members, with a documented in/out-of-scope drop rate (BC_HRP's baseline: 718 reviewed, 173 dropped, 0 false-drops on commercial-signal items).
- [ ] `trial_indications` row counts are non-zero after the CT.gov backfill.
- [ ] `run_scaling_suite` is all-green.
- [ ] (TARGET only) `check_pack_collisions.py` returns clean, or any flagged overlap has been reviewed and explicitly accepted.
- [ ] The 8 scattered hardcoded-literal touch-points (§1.2 item 6) have been checked by hand under INTERIM, or verified via the extended `lint_indication_hardcodes.py` under TARGET (see [07-migration-roadmap.md](07-migration-roadmap.md)'s Phase 0 quick wins, or Phase 4 if deferred).

### 3.2 Shadow period (TARGET only — no equivalent exists under INTERIM today)

- [ ] Pack applied, `check_pack_collisions.py` clean.
- [ ] Indication enters `shadow` state: full live pipeline runs (fetch → keyword gate → relevance LLM → scope rules → `tag_indications`) writing to `article_feeds.is_shadow=true`. Zero client-visible output, zero alerts fire.
- [ ] Default soak: 7 days.
- [ ] `feed_gold_label`/`feed_judge_label` scorecard accumulates against a human-reviewed sample (target ≥ 50 articles).
- [ ] Promotion threshold: ≥ 90% precision on the sampled scorecard (tunable).
- [ ] **First 1-2 promotions under this model must explicitly validate the gate itself**, not just the pack — these scorecard tables have zero historical rows in prod as of this writing, so the first real runs are proving the mechanism works before it's trusted blind. Do not skip a manual spot-check of the scorecard's output against your own read of the sampled articles for the first two indications promoted this way.

### 3.3 Health signals to watch post-go-live

- [ ] `scheduling_health()` (`pharma_ci/app/api/scheduling.py`) — wire into an hourly beat under TARGET (it exists today but is pull-only, called from nowhere automated); under INTERIM, check it manually for the first week.
- [ ] Per-indication processed-article volume vs. its own trailing baseline — this monitor does not exist today (see [03-scaling-bottlenecks.md](03-scaling-bottlenecks.md) ops-observability findings); if you're onboarding before it's built, manually spot-check daily processed counts for the new feed_key for at least the first two weeks. This is the exact blind spot that let a relevance-gate collapse go silently undetected in June 2026.
- [ ] Source health transitions (`pharma_ci/workers/health_tasks.py`, hourly) — existing, per-source, not indication-aware, but worth a manual filter on the new indication's sources for the first week.
- [ ] LLM cost: confirm `llm_usage` (or its equivalent under TARGET's `llm_metering` wiring) is actually recording calls for the new indication's enrich/translate/catalyst/skill lanes — the ledger has 0 rows in prod today because it's wired to only one call site (live transcription).
- [ ] Skill pack validity: confirm every skill family serving this indication has a `spec_format` that resolves to a real `skills_runtime._ENGINES` key, and (if auto-alert-eligible) an entry in `skill_routing.ROUTING` — nothing enforces this automatically under INTERIM.

---

## 4. Client onboarding (new client on an existing indication) — a distinct, lighter flow

A **client** (e.g. Stemline) is not the same thing as an **indication** (e.g. BC_HRP), and onboarding a new client on an indication that is already live is materially cheaper than onboarding a new indication — it never touches the registry, the fetch pipeline, the keyword gate, or the scope gate. It touches only the skills/alerts layer and, under TARGET, tenancy.

### 4.1 INTERIM client onboarding

| Step | Mechanism | Effort |
|---|---|---|
| 1. Decide house format | Reuse an existing render engine (`sections`/`blocks`/`blocks_framed`/`boxed`) if the client's alert shape matches one of the 4 already built; only author a 5th engine if genuinely novel | Minutes to decide |
| 2. Author the skill pack(s) | Hand-write `SKILL.md` frontmatter + builder script + branded template + closed-corpus company background per alert category the client wants | 5-10+ days per family (no generator exists today) |
| 3. Wire auto-routing | Add an entry to `skill_routing.ROUTING` if the skill should auto-fire (currently only 9 of 13 live skills have an entry — the 4 newest Stemline packs do not) | Hours, easy to forget |
| 4. Verify | Confirm `spec_format` resolves to a real engine key; run the pack manually against a sample article before shipping | Minutes, currently the only real QA gate |
| 5. Recipients | Populate `FeedRecipient` rows or `user_indication_assignment` for delivery | Minutes |

There is **no client/tenant concept in the data model that skills bind to** today — a skill is bound to an indication key (`SKILL.md`'s `indications:` frontmatter), and client identity is purely a slug-naming convention (`stemline-*`) plus hardcoded branding in the builder script and template file. Two clients wanting the same indication with different branding is **not representable today** without duplicating the whole pack under a new slug.

### 4.2 TARGET client onboarding

| Step | Mechanism | Effort |
|---|---|---|
| 1. Scaffold the skill pack | `scripts/scaffold_skill_pack.py <slug> --like <nearest-pack>` clones the nearest matching family's `SKILL.md`, builder stub, and corpus skeleton | Minutes |
| 2. Curate branded content | Corpus (company backgrounds), branded template asset, house-style calibration | Days to ~2 weeks (content curation itself is not automated — the scaffolder only removes boilerplate) |
| 3. Register in `skill_registry` | DB pointer (slug, engine, `indications[]`, `client_id`, status, version) — gives admin lifecycle management instead of filesystem-only state | Minutes |
| 4. Grant tenant access | If the client is a distinct tenant: `tenant_indication_grant` row via the AdminPanel "Clients" tab, behind a feature flag with the old hardcoded delivery path kept as fallback | Minutes |
| 5. Interim default | Until the branded family ships, the client's indication is served by the neutral `skills/default-generic-*` family — **not** another client's branded family — closing the branding-leak gap in §2.3 | Automatic |
| 6. Verify | Load-time validator hard-fails any pack with an invalid `spec_format` or missing builder script — the class of defect that shipped silently for `stemline-clinical-data-readouts` is caught before it's offered | Automated |

Client onboarding remains lighter than indication onboarding in both playbooks because it skips registry mutation, fetch/dispatch config, keyword-vocab curation, and scope-gate calibration entirely — the cost is concentrated in skill/branding authoring (step 2), which is genuinely content work (a closed corpus of company profiles, a house-style template) that no design in this study proposes to fully automate. The scaffolder (`scripts/scaffold_skill_pack.py`, [04-target-architecture.md](04-target-architecture.md)) cuts boilerplate to minutes; it does not make a fully bespoke branded family an hours-scale exercise.

---

## 5. Cross-references

- [01-current-architecture.md](01-current-architecture.md) — what the registry and pipeline actually look like today, as-built.
- [02-indication-coupling-audit.md](02-indication-coupling-audit.md) — the full hard/soft/cosmetic coupling inventory referenced throughout §1.2.
- [03-scaling-bottlenecks.md](03-scaling-bottlenecks.md) — why the fetch/pacing/compute layers cap real depth per indication at scale (informs the `pacing_tier`/`source_tier_budget` defaults in §2.1).
- [04-target-architecture.md](04-target-architecture.md) — the full `platform-tiered` component map this playbook's TARGET section assumes.
- [06-capacity-and-cost-plan.md](06-capacity-and-cost-plan.md) — what an indication costs in infra/LLM spend once live.
- [07-migration-roadmap.md](07-migration-roadmap.md) — the phased build-out (Phase 0-9) that turns Playbook A into Playbook B.
- `DOCS/scaling-plan/ADD-AN-INDICATION.md` — the June wizard procedure; still accurate for §1.1 of this document, superseded for everything in §1.2-1.5.
- `DOCS/scaling-plan/GO-LIVE-RUNBOOK.md` — flag inventory and activation order; its `CONFIG_TEMPLATE_ENABLED` "already live" claim is stale (see §1.3 table).

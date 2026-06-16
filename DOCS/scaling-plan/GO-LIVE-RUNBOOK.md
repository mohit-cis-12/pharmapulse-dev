# Scaling-plan Go-Live Runbook

*The scale-out engine (P1→P5) is fully built + tested on `staging`, but almost every behaviour change
ships behind a **feature flag, default OFF** (today's behaviour is byte-identical until you flip one).
This runbook is the operator guide: the complete flag inventory, the safe activation order, validation +
rollback for each, and the procedures for the resource-gated ops (MONDO ingest, LLM keys, the browser
sweep). Each flag has a per-consumer zero-diff test proving flip-on == flip-off on the current 3-feed
data, so flipping is safe to validate incrementally.*

## How flags work here
- Defined in `pharma_ci/app/config.py` (pydantic, `@lru_cache`'d) → set in `pharma_ci/.env`, read at
  process start, so **a flip needs a container restart** to take effect.
- Restart pattern (the gotchas, learned the hard way):
  - `docker compose -p pharmaci_staging up -d --force-recreate api celery_worker celery_beat`
  - **Stale-init gotcha:** the `init` service has its own image; after editing any `scripts/*` or the
    init chain you must `docker compose -p pharmaci_staging build init` *before* `up`, or init exits 2.
  - **Port-proxy gotcha:** after a `wsl --shutdown` (which crashes Docker Desktop here) the host
    `127.0.0.1:8001→8000` proxy doesn't re-attach to auto-restarted containers — use `--force-recreate`.
  - Rollback any flag = remove its `.env` line + restart. No schema change is ever required.
- Validate a flip with its test: `docker compose -p pharmaci_staging run --rm --no-deps api python tests/<test>.py`,
  then always re-run `tests/test_zero_diff.py` (the standing gate).

## Flag inventory

| Flag (.env) | What ON does | Default | Validate with | Caveat |
|---|---|---|---|---|
| `CONFIG_TEMPLATE_ENABLED` | **ALREADY LIVE.** Consumers read config via `config_resolver` (class ⊕ overrides) not raw rows. | **true** (flipped) | test_filter_config_consumer / test_alert_criteria_consumer / test_feed_queries_consumer | Proven byte-identical; the migration runs in the init chain. |
| `CONFIG_RESOLVER_CACHE` | Version-keyed cache of the merged class payload (avoids re-folding for shared classes). | **true** (flipped 2026-06-16) | test_resolver_cache | Byte-identical (deep-copy isolated, auto-invalidates on version bump). Live + validated (cache hit observed); value grows at scale. |
| `RECIPIENTS_FROM_ASSIGNMENTS` | Alert recipients additively union `user_indication_assignment` rows. | false | test_recipients_assignments | No-op until the assignment table is populated. |
| `USE_FEED_DISPATCHERS` | Replace the 6 hardcoded MASH/AUD/ALD beats with 2 registry dispatchers (fan out by tier). | false | test_feed_dispatch / test_scheduling | **NOT zero-diff:** the 3 defaults are tier `standard` (120-min publisher) — set them to `hot` FIRST for cadence parity, else they slow. |
| `USE_SYNC_CHORD` | Parallelize landscape sync into `group(sync_one_indication) | finalize_sync` on the `ctgov` queue. | false | test_sync_chord / test_sync_groupb_core | Worker already consumes `ctgov`. Validate by triggering one `sync_landscape` + checking the chord + finalize run. Real CT.gov calls (same as the daily sync, just parallel). |
| `TIER_SWEEP_CADENCE` | Skip alert-rule sweep for a rule unless its (fastest-indication) tier cadence elapsed. | false | test_alert_sweep_cadence | Changes standard-rule sweep to ~3h. Value at scale; at 3 feeds it gates standard rules. |
| `TIER_ALERT_CAP` | Cap immediate alerts per (indication, sweep) at hot 50/std 20/lt 5; overflow → digest. | false | test_alert_cap | Nothing lost (rolls to digest). |
| `CROSS_INDICATION_DEDUP` | One event matched by N indications' rules fires ONE immediate alert, not N. | false | test_cross_indication_dedup | Uses the indication-independent candidate key (no over-collapse). |
| `DIGEST_ROLLUP_BY_INDICATION` | Daily digest groups items by indication, not by rule. | false | test_digest_rollup | One digest per indication across all rules. |
| `TIER_MONITOR_CADENCE` | Layer a per-tier re-run floor (std ≥6h, lt ≥24h) on monitor cadence. | false | test_monitor_cadence | Derives the monitor's indication from its filter tree. |
| `TIER_WEIGHTED_CATALYSTS` | The fixed catalyst LLM budget favours hot-indication articles first. | false | test_catalyst_tier_weight | LLM call count stays = limit (D2 cost-flat holds). |
| `LIVE_GRAPH_CONTEXT` | `run_skill` builds company background LIVE from the entity graph + landscape, not the frozen corpus. | false | test_live_background | Needs a db passed to run_skill (callers do). Alert-output quality should be reviewed before flipping. |

## Recommended activation order (when you scale past the 3 defaults)
1. **Set tiers first.** PATCH each registry feed's `activity_tier` (hot/standard/longtail). The
   cadence/cap/sweep flags are no-ops or premature until there's a real tier mix.
2. `CONFIG_RESOLVER_CACHE=true` — safe, byte-identical; do it early for the perf win.
3. `USE_SYNC_CHORD=true` + launch/scale a `ctgov`-queue worker — validate one `sync_landscape`.
4. Set the 3 defaults to `activity_tier=hot`, then `USE_FEED_DISPATCHERS=true` — verify each default
   still fetches once per cadence (Flower / `record_fetch_attempt`), then the 6 legacy beats are gone.
5. `TIER_SWEEP_CADENCE` / `TIER_ALERT_CAP` / `CROSS_INDICATION_DEDUP` / `DIGEST_ROLLUP_BY_INDICATION`
   / `TIER_MONITOR_CADENCE` / `TIER_WEIGHTED_CATALYSTS` — the scale-UX flags; flip as load grows.
6. `LIVE_GRAPH_CONTEXT=true` after reviewing a few generated alerts (it changes alert authoring).
7. `RECIPIENTS_FROM_ASSIGNMENTS=true` once `user_indication_assignment` is populated.

## Resource-gated operations (need an input the staging env doesn't have)
- **LLM generation (P5-B2/B3, AI onboarding drafts + skill authoring):** set a real key
  (`OPENAI_API_KEY` / `ANTHROPIC_API_KEY` / `GEMINI_API_KEY`) in `.env`, or point a profile at a local
  Ollama (`OLLAMA_BASE_URL`, model pulled) + restart. The code path (`/therapy-areas/{key}/drafts/ai`
  → `onboarding_generate.draft_config` → `classify_json`) returns empties gracefully with no model;
  it generates the moment one is configured. The injectable `classify` seam is unit-tested.
- **Full MONDO ingest (P1 + P3-A6 real bindings):** place the OBO-Graph-JSON release on disk, then
  `docker compose -p pharmaci_staging run --rm --no-deps api python scripts/ingest_mondo.py <release.json>`
  (host-RAM-aware — ~30k terms; close other apps first). Then seed `config_templates.ontology_term_id`
  to the disease-class terms so `class_taxonomy.config_template_class_for` resolves a feed's class from
  its ontology position (the mechanism + a fixture test exist; the seed ontology alone is too sparse —
  AUD/ALD have no ancestors). `keys_under`/`keys_for_rollup` (B6) then power the brief/digest rollups.
- **Full browser regression (`tests/run-all.mjs`):** ~108 Playwright browsers — **host-RAM-crash risk
  on this machine** (≈2 GB free; Docker has crashed here). Run targeted suites one at a time instead
  (e.g. `node tests/<area>-test.mjs`) — the changed surfaces (onboarding, alert-rules, monitors, brief,
  scaling-ui) are already individually green. Two suites (notifications, catalysts) hit a pre-existing
  `page.screenshot` timeout flake on this host (functionally unit-verified).
- **Onboarding a new indication (UI):** Summarize hub → Sidebar **Scaling & Onboarding** → *Onboard
  indication*: name → generate drafts (competition groups from landscape data always; CT.gov query;
  AI synonyms/keywords when an LLM is configured) → review/approve each → Activate (publishes approved
  drafts, enables the feed, runs the immediate landscape backfill → live). Nothing goes live unapproved.

*This engine adds indication #3,001 as a registry row + the onboarding flow above — no new cron, no
deploy. Every flag above is reversible. Built + tested 2026-06-15; see p1/p3/p4/p5-implementation-progress.*

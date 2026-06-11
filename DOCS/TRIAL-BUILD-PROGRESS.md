# TRIAL BUILD — Loop State
> Build state for the clinical-trial end-to-end vertical (scope: DOCS/TRIAL-BUILD-SCOPE.md).
> Conventions: vertical slice (model → API → worker → UI) + Playwright tests/*-test.mjs per slice; commit per slice on branch `staging`; backend changes → `docker compose build api celery_worker && docker compose up -d`; frontend → `npm run build` (dist is volume-mounted, no container rebuild).
> Status: ⬜ queued · 🟦 in progress · ✅ done (test green + committed).
> Test login: staging-admin@ciscientists.com / change-me-staging (pass via PASS env to tests; tests default to an old password).
> Staging data: 480 CT.gov trials + 212 catalysts synced (MASH 200 / AUD 200 / ALD 80). therapy_areas table created+seeded 2026-06-11 (was missing; also note `resolve_indication_queries` lacks rollback on failure — fix in 1.1).

## Product-owner decisions (locked 2026-06-11)
- Build ALL phases 1–4. Registries (CTIS→ICTRP) in Phase 4 after surfaces.
- Alerts: material-only ≥50; terminal/halt immediate; rest in daily digest; preview-before-enable.
- Keep BOTH: new P026 trial page (embeds change-diff widget) + standalone /trial-changes feed.
- Defaults: keep current grading thresholds (+phase multiplier/calibration non-breaking later); KOL pages CT.gov-PI-only (no PubMed gate); as-of narrowly (version selector + backtest); nightly change detection (no event bus).

## Phase 1 — Trial terminal MVP
- ✅ 1.1 Shared screening engine + trial screener (P017-S001, P019-S001) — app/screening/{model,compile,run}.py + POST /screen + GET /screen/schema/{entity} + src/screening/ generic <Screener> + trial config + Trials tab in Intelligence. rollback bugfix in resolve_indication_queries. tests/trial-screener-test.mjs ALL GREEN (21 checks) 2026-06-11.
- ✅ 1.2 Trial function page + change-diff widget (P026-S001/S016) — GET /trials/{nct} composition (status_history, investigators, latest_version snapshot, changes_summary) + src/trials/{TrialPage,TrialChangeDiffWidget}.tsx + screener row-click wiring. tests/trial-page-test.mjs ALL GREEN (20 checks) 2026-06-11.
- ✅ 1.3 Catalyst calendar + readout window model (P032/P033-S010) — window_start/end + status(scheduled|occurred|cancelled|slipped) + prev_event_date on catalysts; precision/confidence from CT.gov ACTUAL/ESTIMATED flag; 14-day slip detection in sync; <CatalystCalendar> Month+Agenda views (windows lane for imprecise dates); migration script in init chain. tests/catalyst-calendar-test.mjs ALL GREEN (15 checks incl. live slip simulation) 2026-06-11.
  NOTE for Phase 5: tests/catalyst-past-test.mjs + tests/catalysts-ui-test.mjs target the REPLACED old catalysts list (Upcoming/Past toggle testid=catalyst-when, "yours" badge) — rewrite them against the new calendar (and consider re-adding My-Assets highlighting + explicit Past fetch as features).
- ✅ 1.4 Indication-correctness fix (P056-S012) — content-first assignment (validated vs therapy_areas vocab) replaces the feed-key override at enrich_tasks; provenance columns indication_source/confidence/feed_prior on article_ai_analysis + exposed in article+feed APIs; flagged dashed chips in UI; idempotent column script EARLY in init chain (ordering matters — scripts that query the ORM run later); manual backfill script (scripts/backfill_indication_provenance.py — run after Clone-ProdToStaging to quantify mislabels). tests/indication-content-test.mjs ALL GREEN (11 checks, LLM-stubbed deterministic harness) 2026-06-11.

PHASE 1 COMPLETE — trial screener, trial page + change diff, catalyst calendar w/ windows+slips, indication correctness. All four slices green and committed.

## Phase 2 — Source of truth
- ✅ 2.1 Entity resolution + NCT symbology (P068, P069) — canonical_entities (merged_into forwarding) / entity_symbology (NCT unique) / entity_merges (reversible) / resolution_queue; resolve() thresholds: >=0.96 auto-attach, 0.80-0.96 queue+provisional, <0.80 new; sync resolution pass (247 companies, 325 assets, 475 trials, 0 false merges); /resolution/* + /symbology/{scheme}/{id} APIs; Admin Resolution tab w/ review queue + test tool. tests/resolution-test.mjs ALL GREEN (16) 2026-06-11. Fixed React #31 (context JSONB rendered raw).
- ✅ 2.2 Trial→entity graph edges + competes_with inference (P075-S012, P073-S007) — app/trial_graph.py build_trial_graph + infer_competes_with (mutual top-12 cap, inferred=true + rationale meta, never matches the Other/undisclosed MoA bucket, placebo/SoC never linked); GraphStore gains upsert/get_or_create/invalidate idioms (bi-temporal t_invalid, revival = new interval row); wired into sync_all (guarded) + POST /graph/rebuild. Live: 1676 nodes / 2921 edges incl. 110 inferred rivals; idempotent. tests/trial-graph-test.mjs ALL GREEN (12) 2026-06-11.
- ✅ 2.3 Indication ontology DAG (P070-S001) — ontology_terms/synonyms/relations/xrefs (DAG, multi-parent: MASH under Cardiometabolic AND Liver disease); app/ontology.py normalize/ancestors/descendants/indication_keys_for; curated seed (indications + synonyms NASH→MASH NAFLD→MASLD + MeSH xrefs; moa dim from live moa_class values, GLP-1 RA→incretin class); enrichment bridge widens content indications via ontology before TA-vocab filter; /ontology/* API. tests/ontology-test.mjs ALL GREEN (12) 2026-06-11.
- ✅ 2.4 Matrix drill-down + content-resolved corpus + ontology rollup (P028-S010) — GET /landscape/matrix/cell mirrors matrix membership exactly (shared _build_assets); _corpus_counts now scopes article mentions per indication via coalesce(content_indications, indications) (the correctness gate); /landscape/matrix?rollup=Cardiometabolic unions ontology descendants; clickable matrix cells -> inline drill panel -> "Screen these trials" jumps to pre-filtered trial screener (moa+phase chips). tests/matrix-cell-test.mjs ALL GREEN (15) 2026-06-11. NOTE: a docker build once cached COPY stale — verify code-in-container (grep) after rebuilds.
- ✅ 2.5 Explainable PoS on trial page (P045-S002/P046-S005/P051) — GET /trials/{nct}/forecast: probability + uncertainty band + reference class (backoff ladder, Wilson CI, n>=15) + coef*x attributions + model_version + track record; reference_class_fallback on cold start; ?as_of= point-in-time replay w/ LeakageError->422 guard; forecast/resolve.py outcome resolver + weekly beat (Mon 06:40) + POST /forecast/resolve-outcomes; TrialForecastCard on trial page. tests/trial-forecast-test.mjs ALL GREEN (14) 2026-06-11.

PHASE 2 COMPLETE — resolution, symbology, trial graph + competes_with, ontology DAG, matrix drill + content-resolved corpus, explainable PoS. All five slices green and committed.

## Phase 3 — Come-to-you
- ✅ 3.1 Monitor builder + saved screens→monitors (P038-S001, P022-S001) — saved_screens + monitors (inline filter copy, cadence hourly/6h/daily) + monitor_state (hash short-circuit) + monitor_events; evaluate() set-diff + tracked-field diff (status/phase/readout date; terminal flips emit monitor_hit Signals); hourly beat sweep (minute=15); /screens + /monitors CRUD + run-now (= preview-before-enable); Screener Save/Monitor buttons + saved-screens dropdown + CreateMonitorModal (preview->enable/cancel-deletes) + Monitors tab. tests/monitors-test.mjs ALL GREEN (12, incl. live TERMINATED flip) 2026-06-11.
- ✅ 3.2 Unified alert rule engine + digest + preview (P039-S001/S012, P043) — alert_rules (system rules seeded: material>=50 digest, terminal immediate) + alert_digest_items; engine: normalize_candidates(trial_change/monitor_hit/catalyst_slip) -> matches -> sweep (immediate Alert pending_review w/ 24h subject dedup) / digest queue -> daily flush (one digest Alert per rule); preview = would-have-fired-N-in-30d; alerts.article_id made nullable + review queue outerjoin (rule alerts have no article); hourly sweep :25 + daily flush 07:00 beats; Admin Alert-rules tab w/ preview-gated Create. tests/alert-rules-test.mjs ALL GREEN (16, incl. synthetic terminal flip -> live [Rule] alert) 2026-06-11.
- ✅ 3.3 Catalyst impact + position-watch threat (P037-S001/P042-S001) — Catalyst.impact JSONB (magnitude = base(type) x phase x confidence; severity tiers; read-through via live competes_with edges cap 8; components audit trail); recompute on sync tail + admin endpoint; GET /position-watch ranks rival catalysts vs My Assets (threat = magnitude x proximity x pos_factor from refclass PoS); impact chips on agenda rows + collapsible Position-watch card. tests/catalyst-impact-test.mjs ALL GREEN (12; 113 scored, 14 live threats) 2026-06-11.
- ⬜ 3.4 Investigator screener + page (P020, P027, P074 centrality).

## Phase 4 — Breadth + extensibility
- ⬜ 4.1 Multi-registry CTIS then ICTRP + trial_registry_refs + cross-ref dedup (P075-S001).
- ⬜ 4.2 FDA AdComm/PDUFA authoritative catalysts (P076-S006, P035).
- ⬜ 4.3 Export engine XLSX/PPTX trial reports (P092).
- ⬜ 4.4 PQL trial fields + command-bar TRIALS/CHG/FOR + AI run_screen/forecast tools (P089, P001/P002, P009).

## Phase 5 — Full-platform Playwright test & fix loop (user directive)
- ⬜ 5.1 Drive EVERY platform feature with Playwright (all 9 modes), log bugs.
- ⬜ 5.2 Fix → re-test → loop until all green.

## Log
- 2026-06-11: Scope synthesized from all 483 vision files (20-agent workflow). Decisions locked. Staging repaired + populated. Build started.
- 2026-06-11: USER DIRECTIVE — DeepSeek added as 5th provider (openai|ollama|anthropic|gemini|deepseek) across llm.py/_chat (OpenAI-compatible, base https://api.deepseek.com, reasoner skips json response_format), schemas VALID_PROVIDERS, scrape spider (LiteLLM deepseek/<model>), analytics pricing, AI Settings UI dropdowns + per-source override. Key in pharma_ci/.env DEEPSEEK_API_KEY (plaintext DOCS file deleted). All 3 profiles (collation/alert/scrape) switched to deepseek-chat in staging DB. Live roundtrip verified. tests/deepseek-provider-test.mjs ALL GREEN (12 checks).

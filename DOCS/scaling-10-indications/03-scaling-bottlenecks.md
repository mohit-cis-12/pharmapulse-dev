# Bottleneck Register at 10 Indications

Part of the [Scaling to 10 Indications](README.md) study. Builds on [01-current-architecture.md](01-current-architecture.md) (as-built, July 2026) and [02-indication-coupling-audit.md](02-indication-coupling-audit.md) (where indication identity is code vs. data). This document does not propose fixes — remediation design lives in [04-target-architecture.md](04-target-architecture.md), the onboarding-cost fix in [05-indication-onboarding-playbook.md](05-indication-onboarding-playbook.md), and dollar sizing in [06-capacity-and-cost-plan.md](06-capacity-and-cost-plan.md).

Every number below is either read directly from prod (Postgres queries, `docker ps`, git history) or computed by a stated formula from those readings, cross-checked against the operator's own scale_limits math wherever the two overlap. Where a number required an assumption (a pricing tier, a call-volume multiplier, a blended task duration), it is labeled and carried into the **Assumptions Register** at the end — never presented as a bare fact.

## TL;DR

- **Three dimensions are already broken today, not just "at 10x"**: the crawl dispatcher's per-source stagger already exceeds its own 30-minute tick at today's 943 sources (~79 min of stagger); the box already has negative RAM slack at today's ~1.3 effective indications (celery_worker peak + resident Ollama + one live call ≈ 8.9GB against a hard 8GB WSL2 ceiling); and there is zero automated signal for an indication's article flow silently collapsing — which is exactly how the June 2026 DeepSeek relevance-gate incident happened, and would recur today, per indication, undetected.
- **Physics, not code, caps ingestion around indication #6-7**: the Google News channel's single Redis pacing scope (12 req/60s, one egress IP) cannot fit 10 BC-scale indications' query volume inside its own cadence window — the arithmetic breaks at ~6.3 BC-scale indications regardless of how the worker pool is tuned.
- **The two things that made BC_HRP production-grade are both hand-written code, not data**: `app/feed_scope.py`'s ~200-line HR+/HER2- regex module and the Stemline skill-family builders have no generator; a defect of exactly the class this predicts (an invalid `spec_format`) has already shipped silently in the newest skill pack.
- **LLM dollar cost survives 10 indications comfortably (~$530/month projected) but is currently unmeasured**: `llm_usage` has 0 rows over 30 days despite being the designed cost ledger, and the human-review team (7 people, no auto-send) would need to absorb roughly 9x its current alert-review load with no headcount plan.
- **Database/storage survives on raw numbers** (naive 12-month worst case ~30-35GB) but only if retention policies, a missing GIN index, and WAL backups get added first — none exist today.
- **The homonym/cross-tag contamination risk is combinatorial, not linear**: 6 indication-pairs today → 45 pairs at 10, with exactly one hand-written regression test covering one of those pairs (the MASH-into-BC leak that was found in production, not by a test designed to find it).
- **Live-events scaling is a quality-debt and RAM-contention risk, not a compute blocker**: live-call volume is calendar/client-scheduled (5 events/30d today), not article-volume-driven, so it does not inherit the ~8.8x multiplier used elsewhere — but the highlight/exec-summary LLM stages never read indication-pack vocab (raw `feed_key` strings only), so live-shipped artifact quality silently diverges further from the curated feed as more indications get `bc_config`-grade investment and live doesn't.

---

## 1. Compute & Throughput

**Verdict:** No — as built, the system does not survive 10 indications on compute/throughput, and real trouble starts well before indication #10. The single shared 4-slot `celery_worker` is already consuming an estimated ~84% of its total capacity on crawl alone at today's scale (943 sources across 4 indications), and the crawl dispatcher's own fixed per-source stagger already overruns its 30-minute tick interval **today** — this is a present-tense problem. Enrich/DeepSeek call volume itself is not the bottleneck (trivial even at 10x); the bottleneck is that enrich, dispatch, filter, and ctgov all starve behind crawl on one shared worker pool, and the Google channel's single pacing scope caps out around indication #6-7 independent of worker topology.

### Bottleneck table

| What | Evidence | Breaks at | Severity |
|---|---|---|---|
| Crawl dispatcher's fixed `i*5s(+jitter)` per-source stagger already exceeds its own 30-min tick | `pharma_ci/crawler/spiders/listing_spider.py` / `pharma_ci/workers/crawl_tasks.py` stagger formula; 943 sources × 5s ≈ 79 min vs a 30-min tick | Already broken today; ~19x over budget at 6,780 sources (10 indications) | Blocker |
| Single shared `celery_worker` (concurrency=4) serves 6 queues (crawl/crawl_low/filter/enrich/dispatch/ctgov); crawl already consumes the large majority of pool time | `pharma_ci/workers/celery_app.py` (only one worker service, docstring's `QUEUE_CONCURRENCY` target of 62 slots never wired); illustrative time-budget math on 16,167 crawl runs/24h | Crosses 100% of pool capacity before indication #2-3 at BC density; ~6x over at 10 | Blocker |
| Google News channel's single Redis pacing scope (12 req/60s) + one egress IP cannot complete a sweep inside the hot-tier cadence past a handful of BC-scale indications | `pharma_ci/crawler/pacing.py`; BC_HRP alone (226 keyword_rules) already needed a "claim up front" guard because one sweep outlives the 15-min dispatch tick | ~6.3 BC-scale indications | Blocker |
| Enrich queue starved for worker slots (not LLM provider throughput) by the crawl-dominated shared pool | `pharma_ci/workers/enrich_tasks.py`; prior 2026-06-17 no-timeout DeepSeek stall froze all worker slots (real incident, not projected) | Degrades progressively from ~2-3x today's source volume | Major |
| FreshRSS publisher channel re-pulls and re-rule-matches the same global 500-entry unread stream once per enabled feed per cycle; converged single-pass fix exists but is flag-off | `pharma_ci/workers/freshrss_fetch_tasks.py`; `INGEST_NM_ENABLED` unset | Backlog/staleness worsens continuously from indication #5 onward | Major |
| Global flat LLM budget caps (catalyst extraction 120/day, trial-change detection 80+150/day) don't scale with indication count | `pharma_ci/app/catalyst_extract.py` | Per-indication coverage divides roughly by N; no crash, real quality loss | Minor |
| Local Ollama embedding container shares the 16GB host with the crawl fleet's stealth-Chromium CPU load; prior precedent for CPU starvation from local inference on this exact box | memory: duplicate-live-stack-resource-drain (gemma3:4b hit 695% CPU) | Compounds once crawl/enrich contention is already severe | Minor |

### Arithmetic

| Metric | Value |
|---|---|
| BC_HRP article rate (evidenced) | 2,224 scraped-source + 554 google/freshrss = 2,778/7d ≈ 397 articles/day for one BC-scale indication (678 source_feeds, 226 keyword_rules) |
| Current blended total (evidenced) | 261 articles created/24h across all 4 current indications |
| 10 BC-scale indications: sources | 10 × 678 source_feeds = 6,780 vs 943 today = 7.2x current fleet |
| 10 BC-scale indications: articles/day (per-source rate extrapolation) | 397/678 = 0.585 articles/source/day × 6,780 sources ≈ 3,965 ≈ ~4,000/day, a ~15x jump from today's 261/day |
| Enrich (DeepSeek) calls/day at scale | ~4,000/day = 167/hr = 2.8/min sustained — trivial for provider QPS at any commercial tier |
| Google channel ceiling (cross-checked two ways) | 12 req/60s × 120-min hot-tier window = 1,440 query-slots; BC_HRP alone uses 227 queries/sweep → 1,440/227 ≈ 6.3 BC-scale indications is where a sweep can no longer complete inside its own cadence window |
| Google channel at 10 indications | 10 × 227 = 2,270 queries / 0.2 req/s = 11,350s = 3.15h needed vs a 2h budget — 1.6x over |
| Crawl dispatcher stagger, today | 943 sources × 5s = 4,715s ≈ 79 min of stagger vs a 30-min tick — already 2.6x over budget today |
| Crawl dispatcher stagger at 10 indications | 6,780 × 5s = 33,900s ≈ 9.4h of stagger per 30-min tick — ~19x over budget |
| Shared worker pool time-budget (illustrative; assumptions labeled) | concurrency=4 × 24h = 96 worker-hours/day capacity; assuming a blended ~18s/crawl-task (32% stealth-Chromium ~40s, 68% fast curl_cffi ~8s) and today's 16,167 crawl runs/24h → 16,167×18s = 291,006s ≈ 80.8 worker-hours/day ≈ 84% of the entire pool consumed by crawl alone today |
| Shared worker pool at 10 indications (same assumptions, 7.2x sources) | 80.8 × 7.2 ≈ 582 worker-hours/day needed for crawl alone vs 96 available ≈ 6.1x over pool capacity |
| Documented concurrency contradiction | one subsystem read states "crawl queue concurrency 16" as if live; a second (direct `docker ps` + `celery_app.py` read) confirms only ONE worker service at `--concurrency=4` shared across all 6 queues, with the documented 16/32/4/2/8 split "aspirational and NOT wired." The 4-slot figure was treated as authoritative for this analysis. |
| Flat global caps at 10x | catalyst extraction 120/day global → ~12/indication/day at 10x vs a larger share today; trial-change detection 80+150/day global → ~23/indication/day at 10x |
| Beat/dispatch layer (not a bottleneck — verified O(1)) | registry-driven dispatcher is live in prod (`feature_flags.use_feed_dispatchers=true`; `scheduler_runs` shows publisher 6,403 + google 2,150 runs) — 2 beat entries regardless of indication count. Reverting the flag falls back to O(N) hardcoded per-indication beats — a latent regression risk, not a current blocker. |

---

## 2. LLM Cost & Quality

**Verdict:** Raw dollars survive 10 indications comfortably (~$530/month projected, dominated by the Opus `.docx` lane) — but that survival is unverifiable and the two real constraints are human, not financial. There is zero cost telemetry (`llm_usage` empty) and zero quality telemetry (every gold/judge/scorecard table empty), the 7-person human-review team (mandatory, no auto-send) would need to absorb ~9x its current alert-review load with no headcount change in sight, and the homonym/acronym collision surface that already caused one production incident at 4 indications grows combinatorially to 45 pairs with purely reactive, hand-written mitigations.

### Bottleneck table

| What | Evidence | Breaks at | Severity |
|---|---|---|---|
| Zero cost AND quality telemetry: `llm_usage` has 0 rows/30d, wired to only 1 of ~7 call sites; every gold/judge/scorecard table has 0 rows | `pharma_ci/app/llm_metering.py`; `article_filter_log` 0 rows; `feed_gold_label`/`feed_judge_label`/`feed_quality_scorecard`/`class_label_request` all 0 rows | Already broken today, not future | Blocker |
| Human review is the hard wall: every alert is human-gated by design; per-user docx load and review-queue load both grow ~8.8-9x with fixed 7-person headcount | 7 total users, all platform-internal; no per-indication reviewer assignment (`user_indication_assignment` = 0 rows) | ~indication #6-8 given linear volume growth against fixed capacity | Blocker |
| Opus-priced `document/.docx` lane (~82% of projected spend) has NO per-indication or global cap, unlike the catalyst lane's explicit 120/day cap; scales with skill-pack proliferation (~70 packs projected), not just article count | `pharma_ci/app/llm.py`; `pharma_ci/app/skills_runtime.py` | No hard failure point, but likely blows past projections first, plausibly by indication #6-7 | Major |
| Homonym/acronym collision risk grows combinatorially (C(n,2): 6→45 pairs); mitigations are 100% reactive | memory: bc-mash-nav-boilerplate-cross-tag-fix.md (real incident); `app/feed_scope.py` wired for only 1 of 4 indications | Rising probability of a repeat incident as pair count climbs toward 45 | Major |
| Single shared, un-evaluated relevance prompt: vocab grows in one enum, `feed_topic` passes the raw opaque registry key not the human label, no eval/regression harness on the live `enrich()` path | `pharma_ci/app/llm.py` | Any indication needing sub-scope precision beyond keyword matching silently degrades with no measurement to catch it, likely around indication #7-8 | Major |
| Catalyst-extraction coverage dilutes under its own flat 120/day cap as indication count rises (by design, cost-flat); non-EN translation share would spike if a CJK-heavy indication is onboarded | `pharma_ci/app/catalyst_extract.py` | Graceful degradation, mitigated by a `tier_weighted_catalysts` flag | Minor |

### Arithmetic

| Metric | Value |
|---|---|
| DeepSeek pricing (given) | $0.27/M input tokens, $1.10/M output tokens |
| Opus 4.8 pricing (**assumed**, not confirmed against Anthropic's live rate card — document profile runs on `anthropic/claude-opus-4-8`) | $15/M input, $75/M output (typical Opus-tier bracket) |
| Today's total articles/24h (4 indications) vs. BC_HRP-alone read | 261 (llm-inventory metric) vs. ~397/day for BC_HRP alone (sources-fetch metric) — the two subsystem reads conflict ~1.5x, itself evidence no one has reliable volume telemetry |
| Today's enrich (relevance-judge) calls/day | ~200-260 (1 per article past the low-quality-title pre-gate; verdict is a field of this call, not separate) |
| Enrich calls/day at 10 indications | ~2,000-2,600/day, midpoint 2,300 (~8.8-10x) |
| Enrich lane cost/day, today vs. 10 indications | today ~$0.26/day (~$8/mo) → 10 indications ~$2.76/day (~$83/mo) |
| Translation lane cost/day at 10 indications (**assumption**: non-EN share holds at ~3.4%) | ~79 non-EN articles/day → ~158 calls/day → ~$0.29/day (~$9/mo) |
| Catalyst-extraction lane (hard global cap, not indication-scaled) | 120 calls/day flat at 4 OR 10 indications → ~$0.10/day (~$3/mo); coverage per indication dilutes ~2.5x instead |
| DeepSeek-only subtotal | today ~$0.40/day (~$12/mo) → 10 indications ~$3.15/day (~$95/mo), ~8x growth, trivially affordable in isolation |
| Document/.docx (Opus) calls/day, today vs. 10 indications | today 68/7d ≈ 9.7/day → 10 indications **~85/day (floor estimate**; no per-indication cap exists, and skill-pack count could push this higher) |
| Document/.docx lane cost, today vs. 10 indications | today ~$1.67/day (~$50/mo) → 10 indications ~$14.66/day (~$440/mo) |
| **Total LLM spend, today vs. 10 indications** | today ~$2.07/day (~$62/mo) → 10 indications **~$17.81/day (~$534/mo)**, ~82% of it the ungoverned Opus docx lane |
| Embeddings (local Ollama bge-m3, $0 cash cost) | ~48/day today → ~420/day at 10x (8.8x), on one un-mem-limited Ollama container sharing the host with an uncapped celery_worker |
| Reviewer load: docx-alerts/user/day, today vs. 10 indications | today 9.7/7 ≈ 1.4/user/day → 10 indications 85/7 ≈ 12.1/user/day (8.8x), plus pending-review article queue growing from ~45/day (~6.4/user) to ~400/day (~57/user) |
| Homonym/acronym collision surface, C(n,2) | 4 indications = 6 pairs (already 1 real incident) → 10 indications = 45 pairs (7.5x growth vs. 2.5x indication growth — combinatorial, not linear) |
| Cost/quality telemetry actually populated in prod | `llm_usage`: 0 rows/30d; `article_filter_log`: 0 rows; every gold/judge/scorecard table: 0 rows each; admin `/analytics` cost view sums only 2 of ~7 LLM lanes |

---

## 3. Database & Storage

**Verdict:** Survives 10 indications on raw disk/row-count terms — even the naive worst-case 12-month projection lands around 30-35GB, trivial for a single Postgres/TimescaleDB instance — but only if the currently-absent retention, index, and backup hygiene gets added first. `source_crawl_runs`' unmanaged growth (already 33% of DB size at today's ~1 indication-equivalent), the missing `content_indications` GIN index, and nightly full-`pg_dump`-only backups on a RAM-contended single box compound into real availability/recovery risk well before row counts themselves become the problem. TimescaleDB's time-chunked hypertables and the `article_feeds` N:M/`UNIQUE(article_id,feed_key)` shape are already the right design — no new partitioning or engine change is warranted, only retention/index/backup hygiene.

### Bottleneck table

| What | Evidence | Breaks at | Severity |
|---|---|---|---|
| `article_ai_analysis.content_indications` has no GIN index (only the `_proposed` sibling does) | data-model subsystem, direct DB read | First real `tenant_indication_grant` row / first scope-gateway-enforced tenant login | Major |
| `source_crawl_runs` has zero retention/compression policy, already 33% of total DB size | 515,847 rows / 140MB in 27 days, no retention job found | ~19GB/year added by this table alone once source count crosses ~9,000 (10 BC-scale indications) | Major |
| Backup strategy is nightly full `pg_dump` + minio tar only, no WAL archiving/PITR, on a single box with documented RAM-starvation history | `Backup-Production.ps1` | DB crossing high-single-digit/low-double-digit GB, or the first backup-window RAM/I-O contention incident during a live crawl burst | Major |
| 83% of articles+raw_documents rows (filtered_out rejects) retain full raw body text forever, no retention/archival policy | 14,535/17,462 articles filtered_out; 94MB+82MB of full bodies kept | Compounds directly with indication count — every new indication's wider vocabulary surfaces more candidates that fail OTHER feeds' gates | Major |
| FreshRSS is a single-user sqlite backend doing a full global-unread-window rescan per enabled feed per cycle | 472 feeds today, 449 from one BC OPML import | ~10 BC-scale OPML imports ≈ 4,500+ feeds in one sqlite DB, each rescanned by every enabled feed's own task | Major |
| Duplicate/redundant indexes on `article_feeds` (feed_key ×2, article_id ×2) and `user_indication_assignment` (3x each column) | direct DB read | Not breaking today; write-amplification cost scales linearly with projected 530K-3.4M `article_feeds` rows at 10 indications | Minor |
| Single non-managed Postgres instance sharing a 16GB box with uncapped celery_worker, ollama, and API containers | infra-deploy subsystem; memory: RAM-starvation incident | Not a row-count blocker — the exposure is a single-box outage/OOM taking down DB + pipeline together with no HA/replica | Minor |

### Arithmetic

| Metric | Value |
|---|---|
| Current DB size / structure | 428MB total, 122 tables, 379 indexes, 83 FKs (only 11 tables FK-constrained to `therapy_areas.key`) |
| `source_crawl_runs` growth rate today (943 sources) | 515,847 rows/27 days = 19,105 rows/day ≈ 5.2MB/day; no retention (only `llm_usage` has `drop_after=365d`, and it has 0 rows) |
| `source_crawl_runs` @ 10x sources (~9,400) | ≈190,300 rows/day ≈ 51.8MB/day ⇒ ~19GB/year from this one table alone |
| Current ingestion rate (all indications) vs. "BC-equivalent" weighting | 261 articles/24h; portfolio is 86.5% BC_HRP-weighted (15,033/17,375 feed_key-stamped rows) ≈ 1.15 "BC-equivalent" indications today |
| Naive linear 10x (10 BC-scale indications, no tiering) | 261 × (10/1.15) ≈ 2,270 rows/day ⇒ 828,550/year ⇒ ~846,000 total articles after 12 months (≈48x today's 17,462) |
| Why the naive scenario is self-limiting | the Google-pacing math (§1) already can't fit 10 BC-sized indications' query volume — ingestion hits a quota wall before storage does; this is an upper bound, not a forecast |
| Tiered/realistic scenario (**assumption**: ~3 BC-scale + 7 minimal indications) | ≈680 rows/day ⇒ ~248,000/year ⇒ ~265,000 total articles after 12 months (≈15x today) |
| articles+raw_documents storage (~10KB/row combined) | naive: 846,000 × 10KB ≈ 8.5GB; tiered: 265,000 × 10KB ≈ 2.6GB (vs. 176MB combined today) |
| `article_feeds` membership growth (**assumption**: avg overlap 4 naive / 2 tiered) | naive: 846,000 × ~4 avg overlap ≈ 3.4M rows; tiered: 265,000 × ~2 avg ≈ 530,000 rows |
| `article_feeds` index waste today | 8 indexes on one table incl. exact dupes (feed_key ×2, article_id ×2) = 2x write amplification already |
| `article_embeddings` (46MB/3,381 rows, ~13.6KB/row, 19% coverage today) | naive: 846,000 × 19% × 13.6KB ≈ 2.2GB; tiered: 265,000 × 19% × 13.6KB ≈ 685MB — comfortable either way IF an ANN index exists (**unverified** in code) |
| Backup runtime trajectory | at 428MB today, likely low single-digit minutes; naive 12-month DB (~30-35GB combined) could push dump runtime into tens of minutes, contending for I/O/CPU with an uncapped celery_worker on a box already starved once |
| `content_indications` GIN index status | missing on `article_ai_analysis.content_indications`; 3,992 rows today — becomes an unindexed array-overlap scan the moment `tenant_indication_grant` is populated |
| FreshRSS secondary-datastore scale | 472 feeds today (449 from one BC OPML import) on a single-user sqlite backend; 10 BC-scale OPML imports ≈ 4,500+ feeds |
| MinIO alert-docx growth | ~10 docx/day today (68/7d) × ~150KB est. ≈ 1.5MB/day ≈ 550MB/year at current scale; naive 10x ≈ 5.5GB/year — trivial. Live-event media size is **unverified/unsized** in any subsystem read |
| Planner-stats staleness today (pre-growth) | `pg_stat_user_tables.n_live_tup` off by 10-75x on hot tables (alerts: 11 reported vs. 821 real; article_feeds: 122 vs. 5,492 real) — already lagging at 428MB |

---

## 4. Config & Onboarding

**Verdict:** The registry+wizard machinery genuinely gets a new indication "live" (row exists, `get_enabled_keys` picks it up, CT.gov backfill runs, dispatcher schedules it, generic skills serve it) in under a day with zero code — that part of the June design held. But "live" there means live-and-empty: BC_HRP-grade production quality requires ~4-6 calendar weeks of manual data curation plus two categories of hand-written, image-rebuild-gated code (a `feed_scope.py` sub-scope module, a client skill-pack family) that have NO generator or template path today. At 10 indications, if even a third of them need sub-scoping or client branding like BC_HRP does, the onboarding pipeline does not survive as built: it degrades to N independent multi-week manual projects, each touching ~8 scattered hardcoded files the lint guard can't see, with a config side-channel that a disaster-recovery restore or fresh `docker compose up` silently fails to reproduce past the original MASH/AUD/ALD literals.

### Bottleneck table

| What | Evidence | Breaks at | Severity |
|---|---|---|---|
| Sub-scope precision gate (`app/feed_scope.py`) is hand-written Python per indication, no generic mechanism, sits on the hot enrich path, requires an image rebuild per regex iteration | `pharma_ci/app/feed_scope.py`: `_SCOPE_GATES` has exactly 1 entry; `pharma_ci/app/catalyst_extract.py` hardcoded `if indication == "BC_HRP"`; `Dockerfile` `COPY . .` with scripts/app not volume-mounted | 3-4 sub-scoped indications (plausible given several of the 10 could be oncology subtypes/biomarkers) | Blocker |
| Client-branded skill/alert-family authoring has zero generator coverage; demonstrably fragile at N=1 client already | `pharma_ci/app/onboarding_generate.py` has no skill scaffolding; 4 of 7 stemline-* packs still untracked ~5 weeks after BC_HRP onboarding began; `stemline-clinical-data-readouts` ships with an invalid `spec_format` and 502s on every run while still offered in the dropdown | Even 1-2 more client families (20-140 packs at 10x); current single-client authoring effort is not demonstrated to have finished cleanly | Blocker |
| COPY-not-mounted + non-reproducible init chain: every non-founding indication's config is baked into images and absent from both the 112-script init chain and any disaster-recovery step | `docker-compose.yml` init command grep for the 6 bc_config apply scripts returns zero matches; volumes mount only TEMPLATES/skills/DOCS/dist/live_media | First real disaster-recovery restore or fresh-box `docker compose up` past indication #4 | Blocker |
| Manual data curation (asset roster, content vocab, trial acronyms, source list, OPML) has no wizard/template coverage; costs the same multi-week effort per indication regardless of platform scale | `config_drafts._PROMOTERS` covers only 6 thin kinds, none of which is "assets"/"trial_acronyms"/"monitoring_sources"; `config_templates` has 1 row | Any indication count beyond what the analyst team can staff in parallel — ~30 person-weeks of un-automatable labor for 10 indications with current tooling | Major |
| Uncommitted-config risk is live today, not hypothetical, and has moved from `bc_config` (actually clean) to `skills/` (actually dirty) | `git status --short skills/` shows 4 untracked directories serving a live client's pipeline right now | The next `git clone`/disaster-recovery restore/new-box setup, at any indication count | Major |
| ~8 scattered hardcoded-literal touch-points invisible to the one automated guard that exists | `pharma_ci/scripts/lint_indication_hardcodes.py` only scans app/ and workers/ for 2+-key MASH/AUD/ALD literals — misses `feed_scope.py`, `catalyst_extract.py`'s BC_HRP branch, `oncology_feed_keys`, `WorkflowsApp.tsx`'s hardcoded checkbox list, `docxExport.ts`'s brand string | Not a hard ceiling alone, but compounds every other bottleneck; failure mode discovered by users, not CI | Minor |

### Arithmetic

| Step | Automation | Elapsed time | Evidence |
|---|---|---|---|
| 1. Registry row + activate + CT.gov backfill | Automated | <1 day | `pharma_ci/workers/onboarding_tasks.py` |
| 2. AI-drafted starter config (synonyms, keyword_rules, ct_gov_query, competitors) | Semi-automated | ~0.5 day | `pharma_ci/app/onboarding_generate.py`, `pharma_ci/app/config_drafts.py` |
| 3. Content-classification vocab + asset roster curation | Manual, no wizard path | 5-10 working days | git: a1ca0fc (2026-06-17 initial onboard) → 14d7c72 (2026-07-03 robustness pass) = 16 elapsed days for two curation passes alone |
| 4. Monitoring sources + FreshRSS OPML curation & load | Manual curation + automated load | 3-7 working days | 3 overlapping bookmark-export CSVs re-diffed across passes; git: 8f871f9 (2026-06-25) |
| 5. Content sub-scope gate authoring + calibration | Manual code, no generic mechanism | 3-7 working days | `feed_scope.py` 267 lines, 1 entry; calibrated against 718 live feed members, 173 dropped |
| 6. Client-branded skill/alert family authoring | Manual, zero generator coverage | 5-10+ working days per family | 4 of 7 stemline-* packs still untracked ~2 months after onboarding began; 1 of 4 newest packs confirmed broken |
| 7. Scattered hardcoded-literal touch-points | Manual, ~8 files, no linter coverage | 0.5-1 day | `app/config.py`, `scripts/bind_indications_to_mondo.py`, `scripts/seed_ontology.py`, `WorkflowsApp.tsx`, `docxExport.ts`, `skill_routing.py` |
| 8. Image rebuild(s) to persist scripts/config/app changes | Not separately counted (overlaps steps 3-7) | 1-3+ rebuild cycles | api/worker volumes mount only TEMPLATES/skills/DOCS/dist/live_media, not scripts/ or config/ |
| **Total: minimum-viable ("live but empty")** | Steps 1-2 only | **<1 day** | Fully within the documented "no-code/no-deploy" claim |
| **Total: BC_HRP-grade production quality** | Steps 1-8 | **~20-30 working days / 4-6 calendar weeks** | Cross-checked against real git history — not a projection, it is what indication #4 actually cost, elapsed |
| Fraction of total onboarding cost automated by registry + wizard | — | **~1 day out of ~20-30 (roughly 3-5%)** | Everything past the registry row + CT.gov backfill + a thin AI-drafted starter is unautomated manual curation or unautomated manual code |
| Disaster-recovery / init-chain reproducibility | — | 0 of 6 bc_config apply scripts appear in the 112-script init chain | Grep confirmed zero hits; init chain seeds only the original MASH/AUD/ALD hardcoded literals |

---

## 5. Quality & Contamination

**Verdict:** The one mechanism that actually matters for cross-indication leakage — the subject-gate in `app/materiality.py` (cross-tag domination) — is genuinely registry-driven and generalizes to N indications with zero code per new key; it is the pattern to replicate. But the two layers that do the real precision work at BC's production quality bar, `feed_scope.py`'s sub-scope gate and the skill-family engine/tests, are 100% hand-authored per-indication code with no generator, and the one CI hardcode-linter meant to catch this class structurally cannot see it. QA coverage for contamination itself is exactly one hand-written pairwise regression out of 6 possible pairs today; at 10 indications the pair count is 45 and nothing forces discovery ahead of production — the BC leak was found live, not by a test suite designed to find it.

### Bottleneck table

| What | Evidence | Breaks at | Severity |
|---|---|---|---|
| `feed_scope.py` sub-scope precision is a hand-written ~200-line regex module per indication, no generic mechanism, plus a matching hardcoded single-key branch in `catalyst_extract.py` | `_SCOPE_GATES` = 1 entry; docstring-verified 173/718 = 24% noise reduction needed; `test_feed_scope.py` is 100% BC-specific with no template for a 2nd gate | The first additional sub-scoped indication (any oncology receptor/subtype/biomarker-restricted indication) | Blocker |
| Skill-family authoring has no generator and no CI contract enforcing engine/spec_format correctness; a defect of exactly this class already shipped silently | `app/skills_runtime.py` `_ENGINES` is a hardcoded 4-entry dict; `stemline-clinical-data-readouts` declares an invalid `spec_format` → 502s on every run, still offered in the live dropdown | ~40-70 packs (indications 4-6 if each gets BC-parity skill depth of ~7 packs); observed 1/4 newest-pack defect rate extrapolates to ~10 silently-broken packs at 70 | Blocker |
| The scoped-wins skill router's generic catch-all (mash-* declare `indications:["*"]`) makes MASH-branded output the DEFAULT for any indication without its own bespoke family | `app/skills_runtime.py` `skills_for` scoped-wins | Immediately, for every new indication during the gap between "registry row live" and "its skill family shipped" (weeks per §4) | Major |
| Subject-gate regression test hardcodes ONE real pair (MASH vs. BC_HRP) rather than looping over the live registry | `pharma_ci/tests/test_indications.py`; contrast the self-cleaning ZZ*-fixture pattern in `test_indication_rollup_tagging.py` | Pair count crossing ~10-15 (5-6 indications), where reactive prod-discovery can no longer keep pace with 45 possible pairs at N=10 | Major |
| `lint_indication_hardcodes.py`, the one CI guard against this class of coupling, only scans 2+-key MASH/AUD/ALD enumerations — blind to single-key literals, exactly BC_HRP's own pattern | `pharma_ci/scripts/lint_indication_hardcodes.py`: `KEYS=('MASH','AUD','ALD')` | Every future indication needing a scope gate or guardrail list repeats the BC_HRP pattern undetected | Major |
| 8 code-literal MASH/AUD/ALD-only fallbacks are the emergency routing vocabulary during a registry/Redis outage | `app/llm.py`, `app/indications.py` (x2), `app/materiality.py`, `workers/enrich_tasks.py`, `app/skills_runtime.py` (x2), `app/screening/model.py`, `app/clinicaltrials_landscape.py` | Any therapy_areas/Redis outage once indication count exceeds 3 | Minor |
| Tenant/client entitlement isolation has a well-built enumerable-coverage CI gate but zero production exercise | `pharma_ci/tests/test_scope_coverage.py`; `tenants` = 0 rows | First real multi-client deployment where two clients are each granted a subset of the 10 indications | Minor |

### Arithmetic

| Metric | Value |
|---|---|
| Registry indications today | 4 (BC_HRP, MASH, AUD, ALD) |
| Pairwise cross-tag risk today: C(4,2) | 6 pairs |
| Pairwise cross-tag risk at 10 indications: C(10,2) | 45 pairs (7.5x growth) |
| Pairs with a fixed + regression-tested cross-tag leak | 1 of 6 (MASH-nav-boilerplate-into-BC_HRP) |
| Naive extrapolation: undiscovered pairs at N=10 if discovery stays reactive | ~44 of 45 unexercised until found in production |
| `feed_scope.py` sub-scope gates wired | 1 of 4 indications (BC_HRP only) = 25% coverage |
| BC's hand-calibration cost | 718 live feed members reviewed, 173 dropped (24.1% noise) to hit the quality bar |
| `test_feed_scope.py` coverage shape | 15 of 15 test functions (100%) call `bc_hrp_scope_verdict` directly; 0 generic/parametrized scope-gate tests |
| Skill packs today | 13 (6 mash-*, 7 stemline-*) serving 2 house families |
| Projected packs at 10 indications (BC-parity ~7/indication) | ~70 packs (5.4x growth from 13) |
| Known silently-broken pack in the newest onboarding wave | 1 of 4 newest Stemline packs = 25% defect rate, uncaught by test or lint |
| `skill_routing.ROUTING` auto-fire coverage | 9 of 13 skills (69%); extrapolated to 70 packs at same discipline ≈ 22 packs (31%) ship without an entry |
| `lint_indication_hardcodes.py` key coverage | 3 of 4 registry keys (MASH/AUD/ALD); BC_HRP-style single-key literals are structurally invisible to it |
| MASH/AUD/ALD-only fallback literal sites | 8 across `llm.py`, `indications.py` (x2), `materiality.py`, `enrich_tasks.py`, `skills_runtime.py` (x2), `screening/model.py`, `clinicaltrials_landscape.py` |

---

## 6. Ops & Observability

**Verdict:** This dimension does NOT survive 10 indications as-built. The only proactive automated health signal today is a whole-app binary `/health` check (5-min watchdog) plus per-source crawl-transition alerts — there is zero automated detection of an indication's article-flow silently collapsing (the exact June-2026 DeepSeek starvation pattern), and the one piece of code shaped to scale cleanly across indications (`scheduling_health()`, O(tiers) not O(indications)) is wired to nothing and has never fired an alert. At today's 3-4 indications this already required a human to notice the starvation by chance; at 10 indications with a single operator, "eyeball each feed daily" is not a viable strategy and nothing in the codebase currently substitutes for it.

### Bottleneck table

| What | Evidence | Breaks at | Severity |
|---|---|---|---|
| No automated signal for "an indication's feed went silent/starved" — nothing watches processed-article volume per feed_key | `pharma_ci/app/monitoring.py` classifies SOURCES not indications; `pharma_ci/app/monitors.py` is trial/entity-watchlist diffing, unrelated; `article_filter_log` (designed per-stage audit trail) has 0 rows | Already broken at 3-4 indications (how the June starvation incident happened); strictly worse per indication added | Blocker |
| `scheduling_health()` — the one piece of code shaped to scale (O(tiers), not O(indications)) — is never called by any beat task, watchdog, or alert path | `pharma_ci/app/api/scheduling.py`: exactly one non-test caller, an authenticated GET route | Irrelevant at any N until wired — a "never turned on" gap, not a scaling curve, but the cheapest fix available | Major |
| Per-indication config is baked into Docker images via `COPY . .`, not bind-mounted; any curation edit requires a full rebuild that re-runs the ~10-min 112-script init chain | `Dockerfile` `COPY . .`; api/worker volumes mount only skills/TEMPLATES/dist, not scripts/config; memory: prod-deploy-init-hang.md (already caused a 2026-07-16 prod blip) | Scales with edit frequency × indication count; BC_HRP alone took ~4 weeks of July curation/redeploys | Major |
| `source_crawl_runs` (crawl-attempt audit hypertable) grows ~19,100 rows/day with no retention policy; growth is driven by source count, which is driven by indication count | data-model subsystem, direct DB read | ~9,430 sources at BC density → ~135K-190K rows/day → ~1.1-1.6GB/month unbounded, on a box with one prior RAM-starvation outage | Major |
| Dead-source detection exists but nothing auto-culls or auto-demotes chronically unproductive sources; 84% of sources are already dead weight | Only 147/943 sources (15.6%) yielded ≥1 new URL in 7 days (351,842 URLs found → 198 new, 0.06% yield) | A per-source tax, not per-indication, but each new indication adds its own ~85%-dead cohort with no auto-prune | Minor |
| Alert delivery has no per-indication triage signal — one Slack webhook + one email chain serves the whole platform | `Watch-Production.ps1`; prior-art: "one Slack channel for all indications' alerts" | Signal-to-noise degrades roughly linearly with indication count; not a hard ceiling but "watch the channel" stops being viable well before 10x | Minor |

### Arithmetic

| Metric | Value |
|---|---|
| Monitoring layers that exist today | 3: whole-app `/health` binary (5-min watchdog, self-heal + email); hourly per-SOURCE transition monitor; hourly per-user-defined trial/entity screen diffs (unrelated to feed volume) |
| Per-indication feed-volume/starvation monitors that exist today | 0 — confirmed by reading both `app/monitoring.py` and `app/monitors.py` end to end |
| `scheduling_health()` callers found | 1 (an admin GET endpoint) — zero beat/alert callers; tier-freshness SLA table (hot=2h/standard=12h/longtail=48h) is pull-only, never pushed |
| `article_filter_log` rows (designed 3-stage filter audit trail) | 0 — no forensic "why did volume drop" trail exists |
| `source_crawl_runs` growth rate | 515,847 rows/27 days = ~19,100 rows/day, 0 rows have a retention policy attached |
| `source_crawl_runs` projected at 10x source count | ~9,430 sources → ~135K-190K rows/day → ~1.1-1.6GB/month unbounded growth |
| Source productivity today | 147 of 943 sources (15.6%) yielded ≥1 new URL in 7 days; 0.06% URL-to-new-article yield — no auto-cull exists, replicates per new indication |
| Manual one-off backfill scripts for indication-scope/vocab changes, no scheduler | 4 scripts exist |
| Config-change → redeploy coupling | Every vocab/source edit for any of 10 indications needs `docker compose up -d --build`, re-running the ~10-min init chain each time |
| Articles/24h today (~3-4 indications, BC_HRP-dominant) | 261 created (210 filtered_out, 45 processed); ~0.28 articles/day per source (261/943) |
| Projected processed-article review load at 10 BC-density indications | ~9,430 × 0.28 ≈ 2,640 articles/day fetched → at today's ~17% process rate ≈ ~450 processed articles/day across 10 separate `pending_review` queues |
| `n_live_tup` planner-stat staleness on hot tables | 10-75x off (alerts: 11 reported vs. 821 real; article_feeds: 122 vs. 5,492 real) — any manual pg_stat eyeballing would mislead |
| Alert channels serving all indications | 1 Slack webhook (global) + 1 watchdog email recipient chain — no per-indication routing |

---

## 7. Infra Capacity

**Verdict:** The box is already running at negative slack, not comfortable headroom, at today's effective indication count. `celery_worker`'s own observed peak (2.9GB) plus a resident Ollama model (~1.5GB) plus one active live call's reserved 4.5GB sum to ~8.9GB against a hard 8GB WSL2/Docker VM ceiling — the `.wslconfig` file itself documents this as a landmine. 3 indications survive only with immediate hardening; 5 indications breaks the crawl fleet's own self-documented 1,000-source dispatch-tick ceiling and forces an unresolvable RAM-vs-throughput tradeoff on this hardware; 10 indications is architecturally impossible on this box regardless of tuning — it requires either a real hardware upgrade or a topology split before onboarding indication #5, not #10.

### Bottleneck table

| What | Evidence | Breaks at | Severity |
|---|---|---|---|
| Zero RAM slack today: celery_worker peak + resident Ollama model + one active live call already sum to ~8.9GB against a hard 8GB VM ceiling | `.wslconfig` comment (measured 2026-07-20); `docker-compose.yml` mem_limits; `docker info` confirms 8,326,352,896-byte VM ceiling | Already live at today's ~1.3 effective indications | Blocker |
| Crawl fleet at 5 BC_HRP-scale indications (~4,500-4,700 sources) blows past the dispatcher's own self-documented ~1,000-source single-tick ceiling; raising concurrency to compensate pushes RAM past the VM cap | `pharma_ci/workers/crawl_tasks.py` docstring; sources-fetch scale_limits: "browser-tier RAM/CPU exceeds the host long before that" | 5 indications | Blocker |
| At 10 indications, the crawl dispatch-window math (12.5h stagger > 30-min tick) and the Google pacing budget (≥3.2h/cycle vs. a 120-min target) converge on the same box at once | sources-fetch scale_limits table | 10 indications | Blocker |
| `source_crawl_runs` (and 83% filtered_out rejects) grow unbounded with no retention policy; disk erosion compounds with indication-driven crawl volume | data-model subsystem; memory: Docker disk-fill incident (25MB free) | Not a hard block alone, but compounds toward a repeat incident within months at 10x volume | Major |
| Host CPU is a mobile 2-Performance+8-Efficiency-core chip (i5-1235U), not workstation/server-class; already demonstrated CPU saturation (695% CPU) under local LLM inference | verified live `Win32_Processor` read; memory: duplicate-live-stack-resource-drain | Compounds with RAM pressure starting around 5 indications; makes every RAM-driven fix more expensive than the RAM numbers alone suggest | Major |
| `celery_worker` is one uncapped process pool shared across 6 queues of very different priority; a burst on one starves the others simultaneously | `pharma_ci/workers/celery_app.py`: documented target sum=62 vs. one pool at concurrency=4 | Operationally visible around 5 indications; structurally unfixable without splitting into per-queue services | Major |

### Arithmetic

| Metric | Value |
|---|---|
| Host RAM (verified live) | 16,849,256,448 bytes = 15.7 GiB total |
| Host CPU (verified live) | Intel Core i5-1235U: 10 physical cores (2 Performance + 8 Efficiency), 12 logical threads |
| WSL2/Docker VM RAM ceiling (verified live via `docker info`) | 8,326,352,896 bytes = 7.75 GiB hard cap, matches `.wslconfig memory=8GB`; all 12 vCPUs passed through |
| Windows-side headroom after WSL cap | 16GB host − 8GB WSL cap = ~8GB left for Windows + Docker Desktop + local apps — exactly where the prior Claude-Desktop page-out starvation incident occurred |
| `live_worker_interim` + `live_worker_final` hard mem_limit | 2g + 2500m = 4.5GB reserved during an active call |
| `celery_worker` peak (no mem_limit set) | 2,964MB (~2.9GB) observed, serving 6 queues on one concurrency=4 pool |
| Ollama resident footprint | ~1.5GB once bge-m3 loads; historically spiked to 695% CPU when gemma3:4b chat inference ran locally |
| Worst-case simultaneous peak TODAY (celery_worker + ollama + 1 active live call) | 2.9 + 1.5 + 4.5 = 8.9GB > 8GB VM ceiling — already over-budget on paper at ~1.3 effective indications |
| C: free disk (verified live) | 70,360,608,768 bytes = 65.5GB free of ~511GB — healthy now, but hit 25MB free once before |
| `source_crawl_runs` growth (unbounded) | 515,847 rows/27 days ≈ 19,100 rows/day at 943 sources — already the single biggest DB growth table |
| Crawl fleet vs. its own documented ceiling | 943 sources today vs. the dispatcher's own docstring naming ~1,000 sources as the batching-switch point — already ~94% of that self-declared ceiling at effectively 1.3 indications |
| Aspirational vs. actually-provisioned worker concurrency | `QUEUE_CONCURRENCY` docstring wants crawl=16/filter=32/enrich=4/dispatch=2/ctgov=8 (sum=62 slots); compose only ever provisions ONE pool at concurrency=4 |
| Projected crawl fleet at 5x / 10x (BC_HRP-scale replication) | 5x ≈ 4,500-4,700 sources (4.5x the ~1,000-source tick ceiling); 10x ≈ 9,000-9,430 sources (staggered dispatch alone spans ~12.5h; "browser-tier RAM/CPU exceeds the host long before that") |
| Google pacing budget at 10x (app-layer constraint driving infra sizing) | 10 BC-scale indications ≈ 2,270 queries/cycle at a 12-req/60s ceiling ≥ ~3.2h/cycle — cannot fit the 120-min hot-tier cadence |
| Projected `celery_worker` RAM if concurrency raised toward the documented target (**rough estimate, not measured**) | ~5 concurrent stealth-Chromium instances (32% force_browser share of a 16-slot crawl queue) @ ~200-300MB each ≈ 1.3-1.5GB on top of the existing ~2.9GB baseline → pushes celery_worker alone toward 4-5GB, exceeding the entire live-worker reservation and leaving no room for ollama/postgres/live on an 8GB VM |

---

## 8. Live-Events Scaling

**Verdict:** Live-events (CI Scientists Live) is architecturally the most *decoupled* of the eight dimensions — it runs on its own two Celery queues (`live_interim`/`live_final`) and its own mem-limited services, so indication-fleet growth cannot starve a live call the way it starves enrich/dispatch. But "decoupled queues" does not mean "decoupled RAM" or "decoupled quality": the live workers' fixed 4.5GB reservation still competes for the same physical 8GB WSL2 ceiling as the uncapped `celery_worker` (§7's Blocker #1), and the two LLM stages that produce a live event's shipped artifact (`s6_highlights`, `s7_exec_summary`) never read indication-pack vocab — they use raw `feed_key` strings, not `therapy_areas.keyword_terms` or `bc_config`-grade curation — so live-shipped quality does **not** automatically inherit the precision investment poured into a curated feed. This is a real gap in the source study: §7's infra-capacity register nets the live workers' fixed `mem_limit` as a RAM subtraction but never asks whether live-call *volume* scales with the client base, and §2's LLM-cost table omits the Gemini/live lane entirely — despite `workers/live_tasks.py:829-832` being the **one** LLM call site in the entire codebase where `llm_metering.record_llm_usage` is actually wired in (and even that site shows 0 `llm_usage` rows over 30 days, which is itself worth investigating — see Arithmetic below).

### Bottleneck table

| What | Evidence | Breaks at | Severity |
|---|---|---|---|
| `s6_highlights`/`s7_exec_summary` never read indication-pack vocab (`therapy_areas.keyword_terms`, `bc_config` asset rosters) — they use raw `feed_key` strings and an empty default `asset_list=''` | `pharma_ci/app/live/structuring.py` (`s6_highlights(segments, feed_key, feed_label, asset_list='')`); live-events subsystem's own open question: "should highlight quality inherit per-indication curation as indications scale?" — never answered anywhere in 04/05/07 before this edit | Widens per new indication that gets `bc_config`-grade curation but is never wired into structuring — a silent, compounding quality gap, not a crash | Major |
| Live workers' fixed 4.5GB reservation (`live_worker_interim` 2g + `live_worker_final` 2500m) shares the same 8GB WSL2 VM ceiling as the uncapped `celery_worker`, whose footprint grows with indication-driven crawl/enrich volume | Cross-referenced with §7's Blocker #1 (celery_worker peak 2.9GB + Ollama 1.5GB + one live call 4.5GB ≈ 8.9GB, already over the 7.75 GiB ceiling today) | Compounds with §7's timeline — already a live risk, not a future one, once a live call and a crawl/enrich burst genuinely overlap | Major |
| Live-call volume/concurrency scaling with the client base is unanalyzed — no per-indication or per-client cap on live-events volume exists, and it is unverified whether onboarding indications 5-10 (and their clients) increases live-event cadence proportionally | live-events subsystem metrics: 5 events/30d today; memory: `meetily-study-and-scale.md` names a 4-5-**concurrent-call** target as a scale requirement, independent of indication count | **Unverified** — flagged as an open question, not asserted as a breaking point (see Arithmetic) | Minor (under-evidenced; do not read as a confirmed non-issue) |
| The one existing `llm_metering.record_llm_usage` call site in the whole codebase is inside the live vertical, yet `llm_usage` shows 0 rows over 30 days and 06's LLM cost table omits the live/Gemini lane entirely | `pharma_ci/workers/live_tasks.py:829-832`; §2's "zero cost telemetry" finding applies here too — worth checking whether the call site is actually reached in practice | Already a measurement gap today; irrelevant to indication count directly but compounds §2's Blocker #4 | Minor |

### Arithmetic

| Metric | Value |
|---|---|
| Live events, last 30 days (measured) | 5 |
| Gemini calls per ~60-min event (interim windowed transcription + 1 final) | ~12-13, per the live-events subsystem read |
| `event_exec_summary` (Gemini) calls/event | 1 (in prod, `live_gemini_only=True` — only `s7_exec_summary` runs on the Gemini path; the full S1-S6 structuring pass, including a `s6_highlights` call **per feed_key**, only runs on the disabled local-whisper path per the llm-inventory subsystem read — **this nuance is unresolved between two subsystem reads and should be verified directly against `live_tasks.py` before treating either as final**) |
| Gemini calls/month at today's volume | ~5 events × ~14 calls/event ≈ **~70/month** (rough; see caveat above) |
| Gemini API pricing | **Not supplied in source data** — no dollar figure can be computed for this lane; flagged in the Assumptions Register below, same treatment as the Opus-pricing assumption in §2 |
| `live_worker_interim` + `live_worker_final` combined `mem_limit` | 4.5GB, fixed, indication-count-independent (2g + 2500m) |
| Driver of live-event *volume* growth as indications scale | **Unverified.** Live events are calendar/client-scheduled, not per-article-volume-driven, so the ~8.8-9x multiplier used for enrich/translate/document lanes elsewhere in this register does **not** mechanically apply here. If live-event cadence scales with the client base (one plausible but unconfirmed driver), volume could plausibly reach 5-10x today's ~70/month (~350-700/month) by 10 indications' worth of clients — this is a labeled guess, not a measurement, and should not be treated as more precise than that |
| `llm_usage` rows attributable to the live call site specifically | 0 over 30 days (same figure as §2's platform-wide finding) — worth confirming directly whether `record_llm_usage` at `live_tasks.py:829-832` is actually reached on the live-events code path, or whether it is dead/unexercised instrumentation |

**Open question carried forward (from the live-events subsystem study, unresolved before this edit):** should `s6_highlights`/`s7_exec_summary` be wired to indication-pack vocab (`therapy_areas.keyword_terms`, the same curation that feeds `materiality.content_indications`) so live-event highlight quality inherits per-indication curation as indications scale — or is the current generic `feed_key`-only approach an accepted tradeoff for the live vertical? [04-target-architecture.md](04-target-architecture.md) and [07-migration-roadmap.md](07-migration-roadmap.md) now carry this as an explicit open item (see their Risks/Open-items sections) rather than leaving it unaddressed.

---

## Ranked ALL-BLOCKERS List

Blockers ranked by how early each one bites and how much of the platform it takes down, collapsing duplicates that surface under more than one dimension. "Blocker" = breaks the platform's ability to run correctly, not just degrades quality. Items marked *(already broken today)* are present-tense facts read from prod, not projections.

| Rank | Blocker | Dimension(s) | Breaks at |
|---|---|---|---|
| 1 | **Zero RAM slack on the host** — celery_worker peak + resident Ollama + one live call already exceed the 8GB WSL2 VM ceiling on paper | Infra Capacity | *(already broken today, ~1.3 effective indications)* |
| 2 | **Crawl dispatcher's per-source stagger already exceeds its own 30-min tick** — 943 sources × 5s ≈ 79 min of stagger against a 30-min tick | Compute & Throughput | *(already broken today)* |
| 3 | **Zero automated signal for a starved indication feed** — nothing watches processed-article volume per feed_key; the June DeepSeek relevance-gate collapse would recur today, undetected | Ops & Observability | *(already broken today, 3-4 indications)* |
| 4 | **Zero LLM cost AND quality telemetry** — `llm_usage` empty over 30 days, every gold/judge/scorecard table empty | LLM Cost & Quality | *(already broken today)* |
| 5 | **Single shared celery_worker pool starves enrich/dispatch/filter/ctgov behind crawl** — ~84% of pool capacity already consumed by crawl alone | Compute & Throughput | Crosses 100% before indication #2-3; ~6x over at 10 |
| 6 | **`feed_scope.py`'s hand-written sub-scope precision gate has no generator** — one BC-specific regex module, 1 of 4 indications covered, requires an image rebuild per calibration iteration | Config & Onboarding, Quality & Contamination | The first additional sub-scoped indication |
| 7 | **Crawl fleet blows past its own self-documented ~1,000-source dispatch-tick ceiling** — 943 sources today is already ~94% of that ceiling | Infra Capacity | 5 indications |
| 8 | **Client skill-family authoring has no generator; a defect of this exact class has already shipped silently** — `stemline-clinical-data-readouts` 502s on every run while still offered live | Config & Onboarding, Quality & Contamination | Even 1-2 more client families |
| 9 | **Per-indication config is baked into Docker images, absent from the init chain and disaster-recovery** — a fresh `docker compose up` or DR restore reproduces only the founding MASH/AUD/ALD trio | Config & Onboarding, Ops & Observability | First real disaster-recovery restore or fresh box, past indication #4 |
| 10 | **Google News channel's single pacing scope + one egress IP cannot fit a sweep inside its cadence window** | Compute & Throughput, Infra Capacity | ~6.3 BC-scale indications |
| 11 | **Human review is a hard wall** — 7-person team, no auto-send by design, per-user alert load grows ~8.8-9x with no headcount plan | LLM Cost & Quality | ~indication #6-8 |
| 12 | **Crawl dispatch-window math and the Google pacing budget converge on the same box simultaneously** — neither is solvable by RAM/CPU tuning alone | Infra Capacity | 10 indications |

**Below blocker-tier but converging on the same failure window (major, cross-dimension):** `source_crawl_runs`/filtered-out-article unmanaged growth (Database & Storage, Ops & Observability); `scheduling_health()` built but never wired to any alert path (Ops & Observability); the Opus `.docx` lane's ungoverned ~82%-of-spend cost (LLM Cost & Quality); the combinatorial 45-pair homonym/cross-tag surface with 1-of-6 pairs regression-tested (Quality & Contamination); mobile-class host CPU as a soft ceiling independent of RAM (Infra Capacity); live-events' fixed 4.5GB reservation sharing the same over-budget RAM pool as crawl/enrich, and its highlight-quality LLM stages never inheriting indication-pack vocab (Live-Events Scaling). All six compound with, rather than independently cause, the twelve blockers above — see [04-target-architecture.md](04-target-architecture.md) for how the chosen design (platform-tiered) addresses each.

---

## Assumptions Register

Every number in this document traces to either a direct prod read (Postgres query, `docker ps`/`docker info`, `git log`, a `Win32_Processor`/`.wslconfig` read) or a stated formula applied to those reads. Where a formula required an assumption not directly measurable from prod, it is logged here. None of these are invented figures — each is a labeled extrapolation carried forward from the underlying subsystem studies, and each is flagged at the point it's used in the tables above.

| # | Assumption | Value / Direction | Where used | Confidence |
|---|---|---|---|---|
| 1 | Anthropic Opus 4.8 API pricing | $15/M input, $75/M output (typical Opus-tier bracket) | LLM Cost & Quality §2 dollar projections | Low — not confirmed against Anthropic's live rate card; the dominant line item in the $534/mo total rests on this |
| 2 | Document/.docx call volume at 10 indications scales with the same ~8.8x multiplier as enrich | ~85 calls/day | LLM Cost & Quality §2 | Low, stated as a **floor** — no per-indication cap exists today, and skill-pack count (projected ~70 packs) could push this materially higher |
| 3 | Non-English article share holds steady at ~3.4% (9/261) as volume scales | ~79 non-EN articles/day at 10x | LLM Cost & Quality §2 translation-lane cost | Medium — would spike specifically, not proportionally, if a CJK-heavy indication is onboarded |
| 4 | Enrich prompt token count grows modestly at 10x (larger `llm_vocab_block` enum) | ~2,800 input / ~400 output tokens/call | LLM Cost & Quality §2 | Medium |
| 5 | Blended average crawl-task duration | ~18s (32% force_browser stealth-Chromium ≈ 40s, 68% fast curl_cffi ≈ 8s) | Compute & Throughput §1 shared-worker-pool time budget | Medium — no direct per-task timing telemetry was available; derived from the documented force_browser source ratio |
| 6 | 10-indication ingestion scenario: naive linear (10x BC_HRP clone) vs. tiered (~3 BC-scale + 7 minimal) | Naive: ~846,000 articles/year; Tiered: ~265,000 articles/year | Database & Storage §3 all storage projections | High for the tiered case (matches the Google-pacing ceiling's own implied cap); naive case explicitly labeled an upper bound the platform cannot actually reach |
| 7 | `article_feeds` average cross-indication membership overlap at scale | 4 avg (naive) / 2 avg (tiered), vs. 0.31 avg today | Database & Storage §3 | Low — a genuine unknown; depends entirely on how many of the 10 indications are clinically adjacent (e.g. multiple oncology subtypes sharing sources) |
| 8 | `celery_worker` actual live concurrency | Treated the directly-verified `docker ps` + `celery_app.py` read (concurrency=4, one shared pool) as authoritative over a conflicting subsystem read that assumed the documented target (concurrency=16) was live | Compute & Throughput §1, Infra Capacity §7 | High for the 4-slot figure; flagged as an open item to verify via `docker exec celery inspect stats` or Flower before finalizing capacity plans in 06-capacity-and-cost-plan.md |
| 9 | Standard unit of extrapolation: "BC-scale indication" | ~678-943 sources, ~226 keyword_rules, ~397 articles/day, as observed for BC_HRP today | Used throughout every dimension's 10x arithmetic | High as a definition; the open question is how many of the real 10 indications will actually be onboarded at this depth vs. thinner |
| 10 | `celery_worker` RAM if concurrency is raised toward the documented QUEUE_CONCURRENCY target | ~4-5GB (baseline 2.9GB + ~1.3-1.5GB for concurrent stealth-Chromium instances) | Infra Capacity §7 | Low — explicitly labeled a rough estimate, not measured; the underlying peak-RAM data point itself is a single historical anecdote, not sustained-load telemetry |
| 11 | pgvector ANN index existence/type on `article_embeddings` | Unverified in code | Database & Storage §3 | Unknown — flagged as needing direct verification before trusting the embeddings-storage comfort conclusion at scale |
| 12 | MinIO live-event media growth | Unsized in any subsystem read | Database & Storage §3 | Unknown — the one storage line item with zero data; flagged as needing instrumentation before scaling live-events capture across more indications |
| 13 | Gemini API pricing (live transcription + `event_exec_summary`) | **Not supplied in source data** — no rate card figure available at all (contrast Opus, where at least a typical-bracket assumption was made) | Live-Events Scaling §8 | None — this is a genuine data gap, not a labeled guess; do not compute a live-lane dollar figure without first sourcing Gemini's rate card |
| 14 | Driver of live-event volume growth vs. indication/client count | **Unverified** whether live-call cadence scales with the client base at all; if it does, a labeled guess of 5-10x today's ~70 Gemini-calls/month by 10 indications' worth of clients is offered, not a measurement | Live-Events Scaling §8 | Low — flagged explicitly as a guess; the honest position is "insufficient data to project" |

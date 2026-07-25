# Capacity & Cost Plan

## TL;DR

- **The box is already RAM-negative today.** Observed worst-case simultaneous peak (celery_worker's documented 2,964MB + Ollama's resident ~1.5GB + one active live call's hard-reserved 4.5GB) is ~8.9GB against a hard 7.75 GiB WSL2/Docker VM ceiling on a 15.7 GiB host — this is not a 10-indication problem, it is a today problem, at effectively ~1.15 BC-equivalent indications live. A 32GB+ RAM upgrade paired with a desktop-class (non-mobile) CPU is a **hard prerequisite before indication #5**, not a nice-to-have.
- **LLM $ cost survives 10 indications comfortably if tiered and governed, but is currently ungoverned.** At today's scale, total LLM spend is ~$62/month; at 10 indications run at full BC-parity depth (physically infeasible anyway, see below) it would reach ~$534/month, ~82% of it the Opus-priced `.docx` alert lane which has **zero cost cap today**. At a realistic tiered depth (3 BC-scale + 7 standard/longtail indications, the scenario this platform can actually run), projected spend lands around $95-160/month. The `llm_usage` cost ledger has 0 rows over 30 days — none of these projections are independently verifiable from production telemetry today.
- **Two physical ceilings, not code quality, cap how many indications can run at BC_HRP's full depth on one box:** the shared Google News pacing scope (12 req/60s, one egress IP) can't fit more than ~6.3 BC-scale indications inside its own cadence window, and the crawl dispatcher's per-source stagger already overruns its 30-minute tick **today** at 943 sources (~79 minutes of stagger against a 30-minute budget). Reaching 10 indications requires either depth-tiering (most new indications onboard "thin," at roughly a third of BC_HRP's source/keyword-rule depth) or new infrastructure (per-tier pacing scopes, batched crawl dispatch) — not more RAM alone.
- **Storage is not the constraint.** Even the naive worst case (10 indications at full BC_HRP depth, no retention policy) projects to ~30-35GB after 12 months — trivial for a single Postgres/TimescaleDB instance. The realistic tiered scenario with retention policies applied lands around ~5.5GB. The one live risk is `source_crawl_runs` (already 33% of today's 428MB DB, unbounded, no retention policy) and 83% of `articles`/`raw_documents` volume being permanently-retained `filtered_out` rejects.
- **Staged infra evolution, not a rewrite:** Stage 0 (RAM+CPU+DB hygiene, before indication #5) costs a one-time ~$800-1,500 hardware refresh; Stage 1 (staged celery_worker queue split + per-tier Google pacing scopes, before indications #5-6) is config-only, near-zero migration risk; Stage 2 (tenant/branding activation, LLM cost governance) is feature-flagged with fallback. No stage in this plan requires moving off the single-box model.
- **The largest true cost driver in this whole plan is human review labor, and it has no dollar figure anywhere in this document.** Docx-alerts requiring human review grow ~8.8x per reviewer (1.4/day → 12.1/day) and the processed-article review queue grows from ~6.4/reviewer/day to ~57/reviewer/day at 10 BC-density indications, against a fixed 7-person team with no headcount plan. No fully-loaded reviewer labor cost ($/hour) exists anywhere in the source data — this plan states the headcount math explicitly (see "Human review capacity & labor cost" below) but does **not** invent a dollar figure to convert it.

This document is the capacity/cost companion to [03-scaling-bottlenecks.md](03-scaling-bottlenecks.md) (source of the underlying numbers) and [04-target-architecture.md](04-target-architecture.md) (the platform-tiered design this plan sizes). It supersedes the resource-sizing assumptions in `DOCS/Platform-Architecture/12-deployment-environments-and-operations.md` (June 18, predates the live vertical's 3 extra compose services and every mem_limit/flag finding below) — that doc is not edited here.

---

## Method and stated assumptions

Two onboarding-depth scenarios recur throughout this plan, both anchored to figures already established in the bottleneck register (`03-scaling-bottlenecks.md`):

- **Naive / full BC-parity depth**: every new indication onboarded at BC_HRP's actual depth (~678 sources, 226 `keyword_rules`, ~169 `keyword_terms`). This is the register's own "10 BC-scale indications" ceiling case — useful as an upper bound, but the register's own compute-throughput analysis shows it is **not physically achievable** on this platform's shared Google-pacing scope regardless of hardware (see "Compute ceilings" below). Shown for cost-ceiling and disk-ceiling purposes only.
- **Tiered / recommended depth**: the scenario the target architecture ([04-target-architecture.md](04-target-architecture.md)'s `therapy_areas.source_tier_budget` field) is designed to produce — roughly 3 indications at BC-parity ("hot") depth, 7 onboarded "thin" at standard/longtail depth (comparable to today's MASH/AUD/ALD source density). This is the register's own directly-stated 10-indication storage scenario (~265,000 articles/year, ~2.6GB combined `articles`+`raw_documents`, ~685MB embeddings) and is treated as the planning baseline for hardware and cost sizing below.

For the "3" and "5" indication columns (not directly modeled in the underlying subsystem study), figures are **linearly interpolated** between the measured "today" point and the tiered "10 indications" endpoint, using source count and the study's own per-source article-yield rate (~0.25-0.28 articles/source/day, blended across hot and thin tiers) as the interpolation variable. These are flagged as *modeled* throughout, not measured — do not treat them as more precise than they are.

All dollar figures use DeepSeek's stated pricing ($0.27/M input tokens, $1.10/M output tokens) for the collation/alert lanes. The `document` profile runs on `anthropic/claude-opus-4-8` per the live `ai_model_configs` row; no Opus pricing was supplied in the source data, so this plan assumes a typical Opus-tier bracket (**$15/M input, $75/M output — an assumption, not a quoted rate; confirm against Anthropic's live rate card before treating the document-lane dollar figures as firm**).

---

## Hardware sizing table

"Indications" below counts total registry rows (today's 4: BC_HRP hot + MASH/AUD/ALD near-dormant ≈ 1.15 BC-equivalent load). Source counts and article volumes are per the method above.

| | **2 (today, measured)** | **3 (modeled)** | **5 (modeled)** | **10 (tiered, modeled)** |
|---|---|---|---|---|
| Total sources | 943 (measured) | ~1,621 | ~2,299 | ~2,800 |
| Articles created/day | 261 (measured) | ~405 | ~575 | ~680 |
| Enrich (DeepSeek) calls/day | ~230-260 (measured) | ~405 | ~575 | ~680 |
| `celery_worker_crawl` mem_limit (recommended) | 3.5g (single pool today, uncapped, observed peak 2,964MB) | 4g | 5g | 6g |
| `celery_worker_pipeline` (filter/enrich/dispatch) mem_limit | — (shared pool today) | 2g | 2.5g | 3g |
| `celery_worker_ctgov` mem_limit | — (shared pool today) | 1g | 1.5g | 2g |
| `ollama` mem_limit (bge-m3 resident, ~1.5GB observed) | 2g | 2g | 2g | 2.5g |
| `postgres` mem_limit | 2g | 2.5g | 3g | 4g |
| `live_worker_interim` + `live_worker_final` (existing hard caps, indication-count-independent) | 2g + 2500m = 4.5g | 4.5g | 4.5g | 4.5g |
| `redis` / `minio` / `api` / `celery_beat` / `flower` / `freshrss` (combined, recommended) | ~2g | ~2.2g | ~2.5g | ~3g |
| **Sum of recommended hard caps** | **~15.5GB** | **~18.7GB** | **~21GB** | **~25GB** |
| **Observed/modeled worst-case simultaneous peak** (crawl burst + Ollama + 1 live call) | **~8.9GB (measured components)** | ~11GB | ~14GB | ~19GB |
| WSL2/Docker VM ceiling today | 7.75 GiB (hard, measured via `docker info`) | — | — | — |
| Host RAM required | 16GB is already insufficient | 32GB minimum | 32GB minimum | 32GB+ (64GB safer at full tiered load) |
| CPU | i5-1235U, 10 cores (2P+8E)/12 threads — already a soft ceiling (695% CPU incident under local model inference, documented) | same, marginal | desktop-class non-mobile CPU needed | desktop-class non-mobile CPU required |
| Crawl-dispatch tick budget (30-min tick, i×5s stagger) | **Already over budget**: 943 sources × 5s ≈ 79 min vs 30-min tick | ~135 min (worse) | ~192 min (worse) | requires the batched `dispatch_crawl_batch` dispatcher (already built, unscheduled) — linear stagger is unworkable past ~1,000 sources regardless of RAM |

**Read this table as: today's 16GB host is already undersized for what's running on it, before any new indication is added.** The `.wslconfig` file's own operator comment (cited in the underlying study) documents this as a known landmine — a 6GB VM cap was tested and would have let the Linux OOM-killer take `celery_worker`. The sum-of-hard-caps row is a safety ceiling (Docker `mem_limit`s don't all peak simultaneously), but the worst-case-simultaneous-peak row is what actually matters for planning, and it already exceeds the VM ceiling today.

**Every column in the table above sizes PROD's services only.** [07-migration-roadmap.md](07-migration-roadmap.md) Phase 2's own validation gate requires a `docker compose down -v && up` on the **staging** worktree to reproduce indication config from `indication_packs/`. Because prod and staging run on the same physical box today (single-box, sibling-worktree model, no remote — see [01-current-architecture.md](01-current-architecture.md)), staging's footprint stacks on top of the already-negative prod budget during any window both run concurrently. This plan does not carve out separate hardware headroom for that overlap; at minimum, the 32-64GB target in the "Host RAM required" row above should be read as covering occasional staging-concurrent soak windows (a validation run typically needs at least postgres + api + celery_worker + celery_beat running on staging simultaneously with prod's full stack), not as prod-only headroom with staging assumed to never run at the same time. No number in this table currently isolates that staging-concurrent case — flagged here rather than silently assumed away.

### Physical machine reality: this is a new box, not a component swap

The host running production today is a **laptop** (Intel Core i5-1235U — a mobile/BGA-packaged part, not a socketed desktop CPU; verified live via `Win32_Processor` in the underlying study). Every prior mention in this document set of "pair the RAM upgrade with a desktop-class CPU" needs to be read literally: on a laptop, the CPU is not a replaceable component, and RAM is frequently soldered or otherwise constrained by the laptop's own design (not independently verified here — check the specific model before assuming a RAM-only laptop upgrade is even possible). **"32GB+ RAM paired with a desktop-class CPU" means acquiring an entirely new physical machine, not upgrading parts inside the current one.**

**Sourcing the $800-1,500 hardware-refresh figure.** This number recurs throughout this study ([04-target-architecture.md](04-target-architecture.md), this document, [07-migration-roadmap.md](07-migration-roadmap.md) Phase 1) but was never sourced or logged as an assumption until this edit — treat it with the same "labeled planning assumption, not a vendor quote" caution as the Opus/Gemini pricing figures elsewhere in this document. It assumes a refurbished-or-entry-level desktop-class tower/SFF machine (non-mobile CPU — desktop Core i5/i7 or Ryzen 5/7 class, 6-8+ real cores), 32-64GB RAM, and NVMe storage comparable to or larger than the current box's ~511GB, bought used/refurb or as a lower-tier new build. It does **not** include a monitor/peripherals (assumed reused), a Windows license (assumed already owned or reused), or a cloud/VPS alternative (explicitly out of scope for this plan — see "Staged infra evolution recommendation" below). Get an actual quote before committing budget against this figure.

**What this figure does not cover: the migration itself.** Buying the hardware is the cheap, fast part. Cutting a live, single-box, no-HA production system over to it is a separate, unsized operational task — see [07-migration-roadmap.md](07-migration-roadmap.md) Phase 1's new "Physical machine cutover" subsection for the runbook this plan now adds to cover it (Docker Desktop/WSL2 reinstall, all three Docker volumes, Cloudflare Tunnel/DNS reconfiguration, the three git worktrees, and a stated downtime window).

---

## LLM cost model

Full arithmetic, DeepSeek-priced lanes ($0.27/M in, $1.10/M out) unless noted. Opus pricing is the stated assumption ($15/M in, $75/M out — unverified, see Method).

### Enrich lane (relevance + structured extraction, 1 call/article past the low-quality-title pre-gate)

| Stage | Calls/day | Tokens/call (assumed) | Cost/call | $/day | $/month |
|---|---|---|---|---|---|
| 2 (today) | 230 | ~2,600 in / 400 out | $0.00114 | $0.26 | ~$8 |
| 3 (modeled) | 405 | ~2,600 in / 400 out | $0.00114 | $0.46 | ~$14 |
| 5 (modeled) | 575 | ~2,800 in / 400 out (larger `tracked_areas` enum) | $0.00120 | $0.69 | ~$21 |
| 10 tiered (modeled) | 680 | ~2,800 in / 400 out | $0.00120 | $0.82 | ~$25 |

The per-call token growth (~2,600 → ~2,800 input tokens) reflects `app/llm.py`'s `llm_vocab_block` — the relevance prompt's tracked-area enum grows with each enabled indication (`app/indications.py`). Trivial to provider QPS at every stage modeled here (peaks under 1 call/minute sustained).

### Translation lane (non-EN articles, ~3.4% share assumed stable, 2 calls/article: title + body)

| Stage | Non-EN articles/day | Calls/day | $/day | $/month |
|---|---|---|---|---|
| 2 (today) | ~9 | ~18 | $0.033 | ~$1 |
| 3 (modeled) | ~14 | ~28 | $0.051 | ~$2 |
| 5 (modeled) | ~20 | ~39 | $0.072 | ~$2 |
| 10 tiered (modeled) | ~23 | ~46 | $0.084 | ~$3 |

Would spike specifically (not the dominant lane) if a CJK-heavy indication is onboarded — the 3.4% share is a stability assumption carried from today's mix, not a structural guarantee.

### Catalyst extraction lane (hard global cap, deliberately NOT scaled per indication)

Flat **120 articles/day at every stage** (`app/catalyst_extract.py`'s corpus scan, P4-D1 cost-flat-by-design contract) → ~$0.10/day → **~$3/month, unchanged from 2 to 10 indications.** Coverage per indication dilutes instead (each of 10 indications gets a thinner slice of the same 120-slot budget) — a quality tradeoff, not a cost one.

### Document / `.docx` lane (Opus-priced skill alerts — the dominant and currently ungoverned cost driver)

| Stage | Calls/day | $/day | $/month | Note |
|---|---|---|---|---|
| 2 (today, measured) | ~9.7 | $1.67 | ~$50 | 7 skills live |
| 3 (modeled, volume-scaled) | ~15 | $2.59 | ~$78 | |
| 5 (modeled, volume-scaled) | ~21 | $3.71 | ~$110 | |
| 10 tiered (modeled, volume-scaled only) | ~26 | $4.31 | ~$130 | **floor estimate — see caveat below** |
| 10 naive/full-parity (register's own directly-computed ceiling) | ~85 | $14.66 | **~$440** | uncapped, no per-indication limit exists today |

**Caveat, carried forward from the underlying study:** this lane's cost driver is not just article volume — it also scales with **skill-pack count**, which is projected to grow from 13 packs today to ~70 packs at 10 indications (BC-parity depth) if every indication authors its own client-branded family the way BC_HRP's 7 Stemline packs did. If skill-pack governance and the neutral-fallback family (recommended in [04-target-architecture.md](04-target-architecture.md)) don't hold, this lane can run well above the $130/month volume-only floor — realistically toward $250-440/month. **This is the single strongest argument for the explicit per-tenant/per-indication daily cap recommended below**, mirroring the catalyst lane's existing 120/day hard cap.

### Embeddings lane (local Ollama bge-m3 — $0 in dollar terms, real in compute terms)

| Stage | Calls/day |
|---|---|
| 2 (today, measured) | ~48 |
| 3 (modeled) | ~74 |
| 5 (modeled) | ~106 |
| 10 tiered (modeled) | ~125 |

$0 API cost; the real cost is Ollama's resident RAM/CPU footprint, already sized into the hardware table above.

### Live transcription lane (Gemini — `workers/live_tasks.py:829-832`, unpriced)

This lane is carried separately from the table below rather than folded in, because two things distinguish it from every other lane in this plan: (1) it is the **one** LLM call site in the entire codebase where `llm_metering.record_llm_usage` is actually wired in today (per [03-scaling-bottlenecks.md](03-scaling-bottlenecks.md) §8), and (2) **no Gemini pricing was supplied in the source data at all** — unlike the Opus assumption above (a labeled, if unverified, bracket), there is no rate-card figure to even guess from, so this lane is deliberately left **unpriced** rather than estimated.

| Stage | Gemini calls/month (modeled) | $/month |
|---|---|---|
| 2 (today, measured event count) | ~70 (5 events/30d × ~12-13 interim/final calls + 1 `event_exec_summary` per event) | **unpriced — no rate card supplied** |
| 10 (modeled, if live-call cadence scales with client base — unverified assumption) | ~350-700 (a labeled guess, 5-10x today's volume; see §8's Assumptions Register) | **unpriced — no rate card supplied** |

Two things this plan does **not** know and should not pretend to: whether live-event cadence scales with indication/client count at all (live events are calendar/client-scheduled, not article-volume-driven, so the ~8.8x multiplier used for every other lane in this table does not mechanically apply), and what this lane actually costs in dollars. Both are flagged as open items rather than estimated. **Action item, independent of pricing:** confirm the `live_tasks.py:829-832` call site is actually being exercised — `llm_usage` shows 0 rows over 30 days platform-wide, so it is unverified whether this one wired-in site is recording anything in practice, or is itself unexercised instrumentation.

### Total LLM spend by stage

| Stage | Enrich | Translate | Catalyst | Document | **Total/month** |
|---|---|---|---|---|---|
| 2 (today) | $8 | $1 | $3 | $50 | **~$62** |
| 3 (modeled) | $14 | $2 | $3 | $78 | **~$97** |
| 5 (modeled) | $21 | $2 | $3 | $110 | **~$136** |
| 10 tiered, capped (recommended target) | $25 | $3 | $3 | ~$100 (capped) | **~$130-160** |
| 10 naive/full-parity (infeasible ceiling) | $83 | $9 | $3 | $440 | **~$534** |

**The table above excludes the live-transcription (Gemini) lane** — see the "Live transcription lane" subsection above for why: it is the one lane with an active `llm_metering` call site but zero available pricing data, so it is carried unpriced rather than folded into the $62→$534/month range. Every other total in this document should be read as "DeepSeek + Opus lanes only," not "all LLM spend."

Even the worst case ($534/month, DeepSeek+Opus only) is trivially affordable for a real CI business — **the risk here is not the dollar amount, it is the complete absence of cost telemetry to verify any of these projections.** `llm_usage` (`pharma_ci/app/llm_metering.py`'s designed ledger) has 0 rows over 30 days and is wired into exactly one call site (live transcription). The admin `/analytics` cost view sums only 2 of these 7 lanes. **Wiring `record_llm_usage` into every call site is a P0 action item independent of which infra stage the platform is at** — it should not wait for indication #5.

---

## Storage growth projection

Point-in-time today: **428MB total DB** (122 tables, 379 indexes), 943 sources, 17,462 articles.

| | Today | 12mo @ naive/full-parity (10 indications, no retention policy) | 12mo @ tiered + retention (recommended) |
|---|---|---|---|
| Total articles | 17,462 | ~846,000 (~48x) | ~265,000 (~15x) |
| `articles` + `raw_documents` combined | 176MB | ~8.5GB | **~2.6GB** (register's directly-stated tiered figure) |
| `article_feeds` membership rows | 5,492 | ~3.4M (avg ~4 memberships/article, cross-tagged oncology cluster) | ~530,000 (avg ~2 memberships/article) → ~106MB at ~200B/row |
| `article_embeddings` (bge-m3, 1024-dim, 19% coverage) | 46MB (3,381 rows) | ~2.2GB | **~685MB** (register's directly-stated tiered figure) |
| `source_crawl_runs` (unbounded today, no retention policy) | 140MB (515,847 rows / 27 days) | ~19GB/year, still growing, unbounded | ~1.4GB steady-state **with a 90-day retention policy added** |
| **Total DB size (12mo)** | 428MB | **~30-35GB** | **~5.5GB** (modeled sum of the above + base overhead) |

The gap between the two 12-month columns (~30-35GB vs ~5.5GB, a >5x difference) is produced entirely by two cheap, additive changes this plan recommends regardless of indication count: (1) tiered onboarding depth (a policy decision, `therapy_areas.source_tier_budget`), and (2) a TimescaleDB retention policy on `source_crawl_runs` (one SQL statement — it is already a hypertable, mirroring the existing `llm_usage` `drop_after=365d` pattern) plus an archival policy on `filtered_out` article bodies (83% of today's article volume is retained rejects with full raw text, no retention policy).

**Storage is not a blocker at any modeled stage.** Even the naive worst case is comfortable for a single Postgres/TimescaleDB instance on the disk this box already has (65.5GB free of 511GB, measured). The two real risks are operational, not capacity: (a) `pg_dump`-only nightly backups (no WAL/PITR) on a box with a documented RAM-starvation history, and (b) the missing GIN index on `article_ai_analysis.content_indications` (its sibling `content_indications_proposed` already has one) — cheap now, becomes load-bearing the moment `tenant_indication_grant` gets a real row and every scoped read becomes an unindexed array-overlap scan.

---

## Disaster-recovery targets (RTO/RPO) — open question

No document in this study states an explicit Recovery Time Objective (RTO — how long the platform may be down) or Recovery Point Objective (RPO — how much data loss is acceptable) for a real incident. [07-migration-roadmap.md](07-migration-roadmap.md) Phase 1's validation gate originally said only "confirm a restore drill completes within an acceptable window" without defining "acceptable" — that gap is named explicitly here rather than papered over with an invented number.

What the current design **implies**, without ever stating it as a target:

- **Implicit RPO ceiling today: up to ~24 hours.** `Backup-Production.ps1` runs a nightly full `pg_dump` + MinIO tar with 14-day retention (per [01-current-architecture.md](01-current-architecture.md)) — worst case, a failure the moment before the next nightly backup loses up to a day of ingested articles, alerts, and config changes. This is an artifact of the current backup cadence, not a chosen target.
- **With the Stage 0 WAL/incremental backup upgrade** (pgBackRest or equivalent, recommended earlier in this document), RPO could shrink to whatever WAL-archiving interval is actually configured — typically minutes, not hours — but no specific interval has been chosen or documented anywhere in this study.
- **RTO has no implicit value at all.** Nothing in the source data times how long a real restore (from backup, or on new hardware per Phase 1's cutover runbook above) actually takes end-to-end; the closest data point is "nightly `pg_dump` runtime likely low single-digit minutes" at today's 428MB DB size, which is a backup-*creation* time, not a restore-and-verify time, and does not account for the physical-machine-cutover steps (Docker/WSL2 reinstall, tunnel reconfiguration, worktree re-establishment) named in [07-migration-roadmap.md](07-migration-roadmap.md) Phase 1.

**This plan does not set RTO/RPO targets on the operator's behalf** — for a single-box, no-HA system serving a paying client's live alert delivery (Stemline/BC_HRP), that is a business decision (how many hours of downtime and how much data loss are actually tolerable) that should be made explicitly, then used to size the backup cadence and validate against in the Phase 1 restore drill — not left as an open-ended "acceptable window." Recommended next step: pick a number (e.g. "RTO ≤ 4 hours, RPO ≤ 1 hour" is a plausible starting point for a system of this size and criticality, offered here only as an example, not a recommendation) and add it as the explicit pass/fail criterion for Phase 1's validation gate.

---

## Human review capacity & labor cost

Every alert is human-gated by design — no auto-send exists anywhere in the pipeline (per [03-scaling-bottlenecks.md](03-scaling-bottlenecks.md) §2's Blocker "Human review is the hard wall"). This makes the 7-person review team's throughput, not any LLM $ figure, the largest true cost driver in this entire plan — and it is the one cost line item this document cannot dollar-size, because **no fully-loaded labor cost ($/hour or $/reviewer/month) exists anywhere in the source data supplied for this study.** This section states the load math explicitly instead of inventing a rate.

### Load growth (measured today, modeled at 10 indications)

| Metric | Today (measured) | 10 indications, BC-density (modeled, ~8.8x volume multiplier) |
|---|---|---|
| Review team headcount | 7 (all platform-internal; `user_indication_assignment` = 0 rows, i.e. no per-indication reviewer assignment exists) | 7 (no headcount plan exists in any source document) |
| Document/`.docx` alerts requiring human review, per reviewer/day | ~1.4 (9.7 total/day ÷ 7) | ~12.1 (85 total/day ÷ 7) |
| Processed articles in `pending_review`, per reviewer/day | ~6.4 (45 total/day ÷ 7) | ~57 (~400 total/day ÷ 7, per §6's ops-observability projection) |
| Review queues to triage | 1 shared | Up to 10 separate per-feed `pending_review` queues (per-indication, no cross-feed overview exists in the frontend today) |

### What this document does NOT do

It does not convert the above into a dollar figure, because doing so would require inventing a fully-loaded analyst hourly/monthly cost that was never supplied anywhere in the underlying research. **Action item for the operator:** supply a real fully-loaded reviewer cost (salary + overhead, or contractor rate) so this section can be replaced with an actual $/month labor line comparable to the LLM $ figures above — until then, treat the ~8.8x load-growth multiplier as the headline number, not a $0 placeholder implying labor is free.

### Mitigation paths (not mutually exclusive; no path is assumed chosen)

A naive linear response — hiring toward ~62 reviewers to hold today's 1.4-alert/reviewer/day pace at 8.8x volume — is presented here only as a strawman to show why headcount alone is not the answer; nothing in the source data suggests this is intended or planned. Three more realistic levers, none committed to by this plan:

1. **Grow headcount by a smaller, realistic multiple** (e.g. 2-3x, not 8.8x) paired with a per-reviewer throughput improvement — e.g. per-indication-group Slack/queue routing (already recommended in [04-target-architecture.md](04-target-architecture.md)'s Quality-Isolation Model) so a reviewer triages one indication-group's queue instead of one shared undifferentiated stream.
2. **Tiered/partial auto-send for indications with an established quality track record.** The platform-tiered design's shadow-lifecycle precision scorecard (`feed_gold_label`/`feed_judge_label`, [04-target-architecture.md](04-target-architecture.md)) already measures per-indication precision before promotion to live — extending that same scorecard to gate a reduced-friction or partial-auto-send policy for indications that sustain the precision threshold over N consecutive weeks is the most direct way to decouple review load from raw alert volume, but this is **not currently designed or committed to anywhere in this study** — it is named here as the most promising lever, not a decision.
3. **Cap alert volume per indication** (extending the Opus `.docx` daily cap already recommended in §"Document / `.docx` lane" above) so review load has an explicit ceiling per indication regardless of article volume, trading alert completeness for reviewer sustainability.

**This decision — headcount growth, partial auto-send, volume capping, or some mix — is a business call the operator needs to make explicitly before indication #6-8, not a gap this document can close on its own.** See [04-target-architecture.md](04-target-architecture.md)'s Risks section and [07-migration-roadmap.md](07-migration-roadmap.md)'s Phase 9 for where this is now carried forward as an explicit open item.

---

## Staged infra evolution recommendation

```mermaid
flowchart TD
    A["Stage 0: Hardware + DB hygiene\n(before indication #5, HARD prerequisite)"] --> B["Stage 1: Staged compute split\n(queue rename -> physical split, before #5-6)"]
    B --> C["Stage 2: Pacing + depth tiering\n(per-tier Google scopes, before #5-6)"]
    C --> D["Stage 3: LLM cost governance\n(P0, independent of stage)"]
    D --> E["Stage 4: Shadow lifecycle + tenant activation\n(before #6-10)"]
    E --> F["Stage 5: Onboard #5 as benchmark, then #6-10 tiered"]
```

| Stage | What changes | $/month | Migration risk |
|---|---|---|---|
| **0 — Hardware + DB hygiene** | 16GB→32GB+ RAM, desktop-class (non-mobile) CPU; explicit `mem_limit` on every currently-uncapped service; `source_crawl_runs` retention policy; missing GIN index; dedupe `article_feeds`/`user_indication_assignment` duplicate indexes; WAL/incremental backup (pgBackRest) replacing nightly-full-`pg_dump`-only | **~$800-1,500 one-time** (desktop-class refurb/upgrade); $0 recurring | **Low.** Pure additive infra changes, independently revertible, no app-code coupling. Non-negotiable before indication #5 per the hardware table above — the box is already over budget today. |
| **1 — Staged compute split** | `celery_worker`'s task routes renamed to tier-scoped queue names first (still consumed by the single existing worker — a routing bug just changes which queue a task lands on, zero availability risk), THEN physically split into `celery_worker_crawl`/`_pipeline`/`_ctgov` with real `mem_limit`s only after a soak period; fixed-stagger `dispatch_listing_sources` replaced with the already-built-but-unscheduled `dispatch_crawl_batch` | $0 (config-only, same image, same host) | **Low-medium.** The staged rename-then-split sequencing is deliberately chosen over a one-shot split, given this codebase's own precedent of `use_feed_dispatchers` breaking ingestion 3 ways on its first flip. |
| **2 — Pacing sharding + depth tiering** | `crawler/pacing.py`'s single `'google'` Redis scope sharded into `google_hot`/`google_standard`/`google_longtail`; `therapy_areas.source_tier_budget` added as a queryable field, defaulting new indications to standard/longtail cadence, not hot | $0 (config + one new column) | **Low.** Additive; pushes the ~6.3-BC-indication Google-pacing ceiling outward rather than only tiering depth down to fit under it — the one mechanism that actually reduces the physical constraint rather than working around it. |
| **3 — LLM cost governance** | `llm_metering.record_llm_usage` wired into every call site (enrich, translate, catalyst, document, all `classify_json` callers); explicit daily cap on the Opus `.docx` lane mirroring the catalyst lane's existing 120/day cap | Reduces the naive-ceiling exposure from ~$534/mo to the tiered ~$130-160/mo range | **Low.** Pure instrumentation + one governance cap; no shared-state risk. **Should run in parallel with Stage 0-2, not wait for them** — it is a P0/blocker-severity gap independent of indication count. |
| **4 — Shadow lifecycle + tenant activation** | `article_feeds.is_shadow` state + `feed_gold_label`/`feed_judge_label` scorecard gate before any new indication's alerts reach a client; proactive `check_pack_collisions.py` vocab-overlap check at draft→shadow promotion; `tenants`/`tenant_indication_grant` activated behind a feature flag with the old hardcoded delivery path kept as fallback | $0 infra; real analyst review time (7-day default soak per indication) | **Medium.** Touches the live Stemline BC_HRP alert-delivery path when parameterizing client branding — self-flagged risk, mitigated by feature-flagged rollout with fallback. The shadow-gate tables (`feed_gold_label` etc.) have 0 historical rows — the first 1-2 promotions validate the gate itself, not just the indication. |
| **5 — Onboard #5 as benchmark, then #6-10 tiered** | Indication #5 run end-to-end through Stages 0-4 as the real cost/time benchmark, replacing BC_HRP's ~4-6 week actual history as the planning basis; indications #6-10 each assigned a `pacing_tier` + `source_tier_budget` at draft time (standard/longtail by default) | Marginal (~$5-10/mo LLM cost per additional thin indication, per the tiered arithmetic above) | **Low per-indication**, since each onboards independently — a problem with #8 does not block or roll back #6-7 already live. |

**Nothing in this plan requires leaving the single-box, single-Postgres, no-remote model** documented in `DOCS/scaling-plan/GO-LIVE-RUNBOOK.md` and `DOCS/Platform-Architecture/12-deployment-environments-and-operations.md`. The only genuinely new infrastructure spend is the one-time hardware refresh in Stage 0. A multi-host split (dedicated DB host, separate compute host, live vertical isolated) remains explicitly **out of scope for reaching 10 indications** — it becomes relevant only if the business later insists on running all 10 at full BC-parity depth, at which point the binding constraint is external/physical (one egress path's aggregate pacing budget, one host's total compute) rather than architectural, and the next move is a genuinely new moving part (additional egress IPs/proxy infrastructure, or a second compute host) — a real engineering project, not a config change, for a solo operator with no git remote today.

---

## Monitoring thresholds that trigger each stage

| Metric | Current value | Threshold | Triggers |
|---|---|---|---|
| Worst-case simultaneous RAM peak (celery_worker + Ollama + 1 live call) vs WSL2 VM ceiling | **~8.9GB vs 7.75 GiB ceiling — already over 100% today** | >80% of VM ceiling | Stage 0 hardware upgrade — **already triggered; treat as a standing P0, not a future gate** |
| `celery_worker` crawl-queue time-budget utilization (modeled: crawl task-time ÷ total worker-hour pool) | **~84% of the shared 4-slot pool today, crawl alone** | >90%, or observably arriving before indication #3 at BC density | Stage 1 staged queue split |
| Active scrapy/listing source count vs. `dispatch_listing_sources`' self-documented ~1,000-source per-tick ceiling | **943 (94% of ceiling) — already effectively over budget** (stagger math already exceeds the 30-min tick) | >800 (80% of ceiling) | Cut over to `dispatch_crawl_batch` — **already triggered** |
| Combined hot-tier Google query volume vs. the 1,440 query-slot/2h pacing budget | BC_HRP alone: 226-227 queries (~16% of budget) | >1,150 queries/sweep (~80% of budget), i.e. roughly 5 BC-equivalent hot-tier indications | Stage 2 per-tier pacing scope sharding — plan to have this live before committing indication #5 to hot-tier depth |
| `source_crawl_runs` share of total DB size | **33% today, unbounded** | n/a — this should already have a retention policy; no threshold, just do it | Stage 0 retention policy |
| `llm_usage` ledger rows over any 30-day window | **0** | n/a — already a blocker-severity gap | Stage 3 LLM metering wiring — treat as a standing P0, not a future gate |
| Document/`.docx` lane calls/day (uncapped) | ~9.7/day today | Any sustained trend toward the modeled ~26-85/day range without a cap in place | Stage 3 Opus daily cap, before skill-pack count materially grows past today's 13 |
| `feed_gold_label`/`feed_judge_label` scorecard rows | **0, ever** | First real indication-onboarding shadow run | Stage 4 — treat the first 1-2 promotions as validating the gate itself, not just the pack, per the target architecture's own risk disclosure |
| `tenants` / `tenant_indication_grant` rows | 0 (all users platform-internal) | First real second paying client (today only Stemline consumes BC_HRP) | Stage 4 tenant activation — do not build ahead of an actual second-client need |
| Nightly `pg_dump` runtime, or total DB size | 428MB today, dump runtime likely low single-digit minutes | DB size >5GB, or dump runtime >10 minutes | Stage 0 WAL/incremental backup migration |
| Docx-alerts/reviewer/day (7-person team, no auto-send) | ~1.4/day today | >4-5/day sustained, i.e. roughly indication #6-8 at BC density per the "Human review capacity & labor cost" section above | A business decision on headcount growth, partial auto-send, or a per-indication alert-volume cap — **not resolved by this plan**, must be made explicitly before it is forced by backlog |

---

*Sibling docs: [README.md](README.md) (study overview), [01-current-architecture.md](01-current-architecture.md), [02-indication-coupling-audit.md](02-indication-coupling-audit.md), [03-scaling-bottlenecks.md](03-scaling-bottlenecks.md) (source of the underlying capacity/cost/quality numbers used throughout this document), [04-target-architecture.md](04-target-architecture.md) (the platform-tiered design this plan sizes), [05-indication-onboarding-playbook.md](05-indication-onboarding-playbook.md), [07-migration-roadmap.md](07-migration-roadmap.md) (sequencing of the stages above against the broader migration).*

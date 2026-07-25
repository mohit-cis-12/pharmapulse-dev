# Appendix — One VM for 15–20 Indications: Full Analysis

**Date:** 2026-07-24
**Status:** Verbatim output of the multi-agent investigation. [13-single-vm-15-20-indications.md](13-single-vm-15-20-indications.md) is the edited, authoritative summary; read that first. This appendix is the working detail behind it.

**Method:** 57 agents, 0 errors, ~5.3M tokens, ~43 min wall clock.
- 7 parallel code-verified investigations (crawl/egress, compute/RAM, database/IO, LLM throughput, platform+live, config/quality, failure modes)
- 42 blocker- and major-severity claims independently adversarially verified — **30 refuted or materially narrowed, 12 survived**
- 4 hardware specifications derived independently under different lenses (demand-first, burst-first, longevity-first, value-first)
- 3-judge panel scoring realism / headroom / value → winner `demand-first` (75/65/73/71)

**Confidence: medium.** The largest single term in the vCPU model (the crawl lane, 8.10 of 16.62 vCPU) rests on an unmeasured ~6 core-seconds per browser render and an unmeasured browser-escalation rate. §8 lists what to measure and how.

---

Every load-bearing claim is now verified against the actual files. Writing the report.

---

# ONE VM, 15–20 INDICATIONS: THE DEFINITIVE ANSWER

**Repo:** `c:\Dikshant\Platform\pharmapulse-ci v5` · **Date:** 2026-07-24 · All code claims verified by direct read this session.

---

## 1. VERDICT

**Yes — one VM can run 15–20 indications with full crawl and full platform functionality, but only at *tiered* depth and only after roughly 13–18 developer-weeks of changes; the hardware is the smaller half of this project.**

The conditions, precisely:

| # | Condition | Why it is non-negotiable |
|---|---|---|
| C1 | **Tiered depth, not uniform BC_HRP depth.** 3–5 indications at BC_HRP's ~678-source density, the remaining 10–17 at 13–35% of that (~60–170 sources each). | 20 × BC depth = ~9,760–13,560 sources needing ~19,520 listing crawls/h and ~81 concurrent Chromium slots → a 64–96 vCPU / 128–192 GB box *and* 4–5 saturated egress identities. That machine exists and is still one box, but it is a different purchase. See §7 — you cannot staff it either. |
| C2 | **The single Celery prefork pool must be split into lanes.** | `docker-compose.yml:226` is a static `--concurrency=${CELERY_CONCURRENCY:-4}`. A 32-core box runs exactly 4 slots. Every purchased core is idle until this ships. This is the binding constraint (§2). |
| C3 | **4 additional public IPv4 on the one NIC (5 total), *plus* the `pacing.py:82` key change.** | `crawler/pacing.py:82` builds the rate key as `f"pacing:rate:{scope}"` with no egress dimension — verified. Buying IPs today buys literally nothing. |
| C4 | **`mem_limit` + `cpus` on every service, with `sum(mem_limit) < physical RAM`.** | Verified: 13 services, only 2 have `mem_limit` (`:277` 2g, `:311` 2500m), **zero** have `cpus`. On one box an uncapped crawl burst OOM-kills the co-resident Postgres. |
| C5 | **Postgres: explicit `max_connections`, pgbouncer, retention on `source_crawl_runs`, and the timescaledb-tune re-run.** | Verified: `docker-compose.yml:2-23` sets no `command:`; the only `add_retention_policy` in the entire repo is `scripts/convert_llm_usage_hypertable.py:32`. |
| C6 | **~1.5 FTE of steady-state curation staffing, plus 0.8–2.3 person-years of onboarding backlog.** | §7. This, not hardware, is the real ceiling at 15–20. |

### What genuinely cannot be done on one box, no matter the spec

**(a) Survive its own total loss.** One kernel, one page cache, one Docker daemon, one Postgres, one failure domain. An OOM in the crawl worker, a full filesystem, or a Docker-engine failure takes the client-facing SPA, the API, the alerts and Live down *with* the crawler. This project has three disk-fill outages, a RAM-starvation incident and a total Docker-engine outage on record in the last two months.

*Single-box workaround (partial, and you should do all of it):* off-box WAL archiving (pgBackRest/wal-g) bounds **RPO** to minutes — it does not bound RTO. LVM/ZFS snapshots every 15–30 min give near-instant rollback from the far-likelier bad-migration/bad-deploy case. An NVMe **mirror** removes single-device failure, the most probable hardware fault. Blue/green of the *stateless* tier behind a local reverse proxy (two app stacks sharing one postgres/redis/minio) removes deploy downtime from the user-visible path — and needs no second machine. What none of it covers is loss of the machine: cloud VM with provider snapshots = 15–30 min RTO; owned metal in an office = **days**. Decide that before anything else.

**(b) Beat a third party's per-identity rate limit with cores.** No core count changes what one IP may ask `news.google.com/rss/search`. *Single-box workaround, and it is a good one:* 4–5 egress identities on one NIC (permitted — these are IPs, not VMs) plus OR-batching the queries for a ~9x request reduction. Together these cover even 20-at-BC-depth. The residual unshardable piece is `crawler/fetcher.py:99-110`'s `gnewsdecoder(url, interval=1)` — a third-party library with no `proxy` or `interface` argument, paced on the same `"google"` scope at `fetcher.py:106-107`. Its 30-day Redis cache keeps volume low; wrap or replace it eventually.

---

## 2. THE BINDING CONSTRAINT

### It is one Celery prefork pool of 4 slots — with `time.sleep()` living inside those slots.

```
docker-compose.yml:220-227
  celery_worker:
    command: >
      celery -A workers.celery_app worker
      --loglevel=info
      --concurrency=${CELERY_CONCURRENCY:-4}
      --queues=crawl,crawl_low,filter,enrich,dispatch,ctgov
```

No `--pool` flag → Celery default **prefork** (OS processes). `.env` has no `CELERY_CONCURRENCY` override, so 4 is live. That one pool serves all six crawl-side queues. Meanwhile:

```
crawler/pacing.py:66    time.sleep(delay)      # human_pause, mean 6.175 s
crawler/pacing.py:92    time.sleep(cooldown)   # macro pause, 30-60 s
```

These sleep inside a **whole OS process**. A BC_HRP Google sweep is 227 queries × 6.175 s = **1,402 s = 23.4 minutes of pure sleep holding 1 of 4 slots** — and `workers/feed_fetch_tasks.py:136` documents exactly that ("sweeps for ~25 min"). Four concurrent sweeps starve enrichment, full-text fetch, *and the dispatcher tick itself* for 23 minutes.

The insult on top: `workers/celery_app.py:156-157` documents `dispatch` as "a cheap, low-concurrency lane so the dispatcher always ticks even when crawl is saturated." **There is no such worker.** It is the same 4 slots. And `workers/celery_app.py:84-85` declares the correct per-queue numbers — `{"crawl": 16, "filter": 32, "enrich": 4, "ctgov": 8, ...}`, 62 slots total — as dead config that nothing reads.

**Why a bigger machine does not beat it.** `--concurrency=4` is a literal in a compose command. A 96-core box runs 4 slots. And you cannot simply raise the number, for two independent reasons:

1. **Prefork children are expensive.** The measured `celery_worker` peak is 2,964 MB at concurrency 4. Even on the honest marginal model (base ~600 MB + ~120 MB per additional Python child + ~400 MB per child *currently holding a Chromium*), 60 slots is 600 MB + 7.2 GB + up to 24 GB = well past what any sane cap allows for one container.
2. **The tasks that need the most concurrency need the *wrong kind* of concurrency.** Feed fetches are >95% `time.sleep`. 48 of them belong in one process as greenlets (~2 GB), not 48 OS processes (~36 GB). The compose file already proves the pattern exists — `docker-compose.yml:268-272` explicitly sets `--pool=threads --concurrency=12` for `live_worker_interim`.

**Why a compose edit does beat it.** Split by workload physics, on the same box:

| Lane | Pool | Concurrency | Queues | Why |
|---|---|---|---|---|
| `celery_worker_feed` | gevent/threads, 1 process | 48 | feed fetches | >95% sleep, ~0 CPU → ~10x capacity for ~2 GB |
| `celery_worker_crawl` | prefork | 16 | `crawl,crawl_low` | genuinely Chromium/CPU-bound |
| `celery_worker_pipeline` | prefork | 8 | `filter,enrich,dispatch` | dispatcher can never be starved |
| `celery_worker_ctgov` | prefork | 4 | `ctgov` | third-party backoff isolated |

2–3 days of work. It is the prerequisite for every other item on this list.

---

### CORRECTION: the prior study's "physical ceiling" on Google News pacing was **narrowed and reclassified**. This is the single most important correction in this report.

The prior study (`DOCS/scaling-10-indications/`) named two constraints as **physical rather than code-quality**. Both were wrong in that classification.

#### Claim (a): "the shared Google News pacing scope (12 req/60s, ONE egress IP) cannot fit more than ~6.3 BC-scale indications." — **NARROWED, and it is soft, not physical.**

Four corrections, all verified this session:

**1. The 12/60 limit is not physical — it is our own literal.**
```
crawler/pacing.py:82    key = f"pacing:rate:{scope}"
crawler/pacing.py:87    if count > 12:
```
`12` and `60` are bare literals with no settings hook and no measurement behind them. They front Google's real per-IP limit, which **nobody has measured**. Every capacity number in both studies derives from an unvalidated constant.

**2. "ONE egress IP" is a property of the current provisioning *and of `pacing.py:82`*, not of one-box architecture.** The Redis key has no egress dimension, so all workers, IPs and proxies share one budget. One VM can carry 4–8 IPs on one NIC. Change the key to `f"pacing:rate:{scope}:{egress_id}"` and the budget multiplies by N. This is ~3–4 days, not a hardware fact.

**3. The limiter is *permissive*, not restrictive.** Verified at `pacing.py:92-93`: the 13th caller sleeps `U(30,60)` and then **`client.delete(key)`** — it destroys the window instead of letting it expire. Achieved throughput therefore *grows* with worker concurrency rather than being pinned at 720–960/h. The consequence of exceeding budget is slipped cadence and staler feeds, not breakage — and the code already handles the real signal: `workers/feed_fetch_tasks.py:183-194` aborts a sweep after 3 consecutive 429/503s.

**4. The "6.3 indications" figure assumes *every* indication runs hot at BC depth.** Under the tier cadences that already exist in `app/scheduling.py:41-43`, 20 **tiered** indications need:

```
google scope: 3×227/2h + 7×80/6h + 10×40/12h + ~12 decoder hops
            = 340.5 + 93.3 + 33.3 + 12  =  ~480 req/h
available per identity: 12 / max(60 s TTL, ~45 s cooldown) = 720-960 req/h
```

**That fits on one identity at 50–67% utilisation.** The honest statement is: *one egress identity caps you at roughly 6–8 **hot** BC-depth indications; 15–20 fit if at most 3–5 are hot.*

**5. And the constraint that actually binds first in the tiered model is not Google at all — it is the `publisher` scope, because of a bug.** `crawler/spiders/rss_spider.py:135` paces on `scope="publisher"`, and `workers/crawl_tasks.py:138-148` `dispatch_rss_sources` fires **every** active RSS source every 30-min tick with **no `crawl_frequency_minutes` due-check** — verified by direct read; contrast `dispatch_listing_sources` at `crawl_tasks.py:91-111`, which *does* have one. That pushes publisher demand to ~1,109 req/h (1.2–1.5× over one identity) where google is at 480. Fix the due-check and publisher drops to ~350 req/h.

#### Claim (b): "the dispatcher stagger overruns its 30-minute tick today: 943 × 5s = 79 min." — **REFUTED on magnitude, confirmed on mechanism.**

The formula is real:
```
workers/crawl_tasks.py:117    countdown=i * 5 + random.uniform(0, 4)
```
But **N is not 943.** Verified at `crawl_tasks.py:91-111`, the task filters to `status == active` **AND** `scraping_method in (scrapy, playwright)` **AND** a `crawl_frequency_minutes` due-gate with a 5-minute grace. With 875 active and the 240/360/720-minute cohorts skipping most ticks, the due count is an **ESTIMATED 650–750**, giving ~55–63 min of stagger against a 30-min tick — **~2× over, not 2.6×**. Same direction, different severity.

The measured reality confirms this: `source_crawl_runs` shows 515,847 rows over 27 days = **796 crawls/hour**, which is ~83% of the 4-slot pool's ~960/h capacity — **not the 196% the naive `943 × 2/h` model predicts.** The due-gate is already doing real work. *(Resolving investigation disagreement #1: the measured 796/h is the number to size from, not the modelled 1,886/h.)*

And the remedy already exists in the codebase:
```
app/scheduling.py:156-162    def jittered_offset(i, n, window_s):
    slot = window_s / n
    return (i / n) * window_s + random.uniform(0, slot)
```
O(1) in window occupancy by construction — n fetches always fill exactly `window_s`. Already used by the feed dispatcher. Half a day to apply it at all three sites.

#### Bonus correction: the prior study's recommended fix is a no-op.
It recommends scheduling the built-but-unscheduled `dispatch_crawl_batch`. **Scheduling it today dispatches zero sources.** Verified: `crawl_tasks.py:30-37` matches `crawl_batch_group` against `{regulators, company_ir, clinical, trade_press, newswires, batch_1..batch_11}`, but every seeder writes a different vocabulary (`bc_monitor`, `bc_pubmed`, `bm_*`, `urllist_*`, `imported`, `intl_monitoring`). It also uses a bare `crawl_source.delay(str(source_id))` at `:65` — **no countdown, no due-check** — so if you *did* fix the vocabulary it would fire an unthrottled burst with the freshness gate removed. `workers/celery_app.py:262` even documents that it is not scheduled. **Fix it properly or delete it; do not schedule it as-is.**

---

## 3. THE SPECIFICATION

### PP-CI-ONEBOX-32/96/1000-NVMe-M

Single Ubuntu 24.04 x86-64 host. 15–20 indications at tiered depth, 4–5 concurrent Gemini-mode Live calls, 5 egress identities on one NIC.

| Dimension | Spec | Derivation |
|---|---|---|
| **vCPU** | **32** | Sustained additive table = 16.62 vCPU. +40% uncertainty loading on the crawl term (8.10, i.e. 49% of the total, resting on an unmeasured ~6 core-s/browser-render) = **19.86**. ÷ 0.70 utilisation target = **28.4** → smallest standard rung = 32. |
| **RAM** | **96 GB** | Sum of `mem_limit` = **74.75 GB**; + host/kernel/Docker/systemd/sshd 3 GB = 77.75 GB committed ceiling; **18.25 GB (19%) unallocated**. Discipline: `sum(mem_limit) + host < physical`, so caps are **admission control**, not merely blast-radius limiters — the global OOM killer can then never arbitrate and Postgres can never be its victim. |
| **Disk** | **2 × 1 TB NVMe, mirrored (ZFS mirror or mdadm RAID1) → 1 TB usable** | 24-month projection ~219 GB (below). 1 TB = 78% free, clears the 20%-per-mount rule with room for a `pg_repack` of the largest table and 48 months of growth. The **mirror** removes single-device failure — the most probable hardware fault and the only one this plan otherwise answers with a 1.5–3 h restore. A mirror is redundancy *on* one box, not a second box. |
| **Disk type** | Direct-attached NVMe, ≥20,000 sustained random-**read** IOPS, ≥5,000 random-**write**, ≥500 MB/s sequential | Read floor is set by the unwindowed pgvector dedup scan (`app/dedup.py:61-75` orders by cosine distance over the whole embedding table with the filter applied via a JOIN) plus 7-day-default chunk fan-out (`alembic/versions/0001_initial_schema.py:98-102` calls `create_hypertable` with no `chunk_time_interval`). Drops below 2,000 once both are fixed — **buy for the unfixed case**, the fixes are weeks out. **Explicitly NOT a default cloud network volume:** AWS gp3 ships at 3,000 IOPS / 125 MB/s. |
| **LVM layout** | `/var/lib/docker` 150G · PGDATA 300G · pg_wal 50G · minio 50G · live_media 150G · backup staging 150G · prometheus 40G · root/logs 60G · **~50G unallocated in the VG** | Three disk-fill outages on record, one hitting 25 MB free and PANICking Postgres. On a shared root a full filesystem takes the whole product down; separate volumes convert it into one degraded service. The unallocated VG remainder is for thin snapshots and emergency extend. |
| **Network** | Any 1 Gbps NIC | Sustained 4 Mbps tiered / 15 Mbps at BC depth, peaks ~60 Mbps. **Bandwidth is a non-issue at every size** — the constraint is request *count* and egress *identity*. **Do not buy 10 GbE.** |
| **Egress identities** | **5 public IPv4 on the one NIC** (1 primary + 4 secondary), ~$1–2/mo each | Per-identity capacity ~800 req/h/scope. Tiered-20 needs ~480 google + ~1,109 publisher (→~350 after the due-check fix). 5 identities = ~4,000 req/h/scope, which covers even 20-at-BC-depth (2,270 + 3,193) with margin, plus backfill headroom. |
| **GPU** | **None** | `app/config.py:181` `live_gemini_only=True` → `workers/live_tasks.py:113-114` returns before loading any local ASR model. Enrich is cloud DeepSeek. Embeddings are bge-m3 at ~161 calls/day = 0.083 vCPU. A GPU changes nothing. |

**Procurement constraint:** specify free DIMM slots to 256 GB and a socket/instance family where 32 → 48 → 64 vCPU is a stop/resize/start (single-socket EPYC 9004/9005 with 12 DIMM slots populated at 8, or an equivalent cloud family). For a user who has ruled out a fleet, growth must be a **resize path**, not a second purchase discovered in twelve months.

### Sustained vCPU derivation

```
crawl listing lane (browser render + parse)   8.10   [99,500 crawl_source runs/day x 7 core-s / 86,400]
postgres (1.5 write + 1.5 interactive read)   3.00
api / uvicorn 4 workers (Chromium REMOVED)    1.50
monitoring (prom+grafana+cadvisor+exporters)  1.50
redis + minio + beat + flower                 1.00
freshrss sequential PHP cron (3,051 feeds)    0.70
live, 5 concurrent, Gemini mode (ffmpeg only) 0.50
fetch_full_text (~50% escalate to browser)    0.16
ollama bge-m3 (161 embeds/day)                0.10
enrich local (JSON parse + entity writes)     0.05
alert renders (170/day x 5 CPU-s = 14 min/d)  0.01
                                            ------
SUSTAINED                                    16.62 vCPU
+40% loading on the crawl term (+3.24)       19.86
/ 0.70 utilisation target                    28.4  -> PROVISION 32
```

**Falsifiable in both directions:** if the browser-escalation rate is ≤20%, this box has ~40% headroom. If it is 90%, it is at its limit and the browser-fallback fix (§4) becomes mandatory rather than optional. That is why §8 gates further CPU purchase on one week of measurement.

### 24-month disk projection (tiered-20, before retention is deployed)

```
postgres (articles+raw_docs 10.3 + source_crawl_runs 22.9
          + embeddings 2.6 + feeds/analysis 1.9 + indexes)     ~40 GB
docker images (~8 GB/tag x 3) + build cache                     30 GB
logs (capped 100m x 3 x ~18 containers) + prometheus 30d        30 GB
minio (alert .docx/.pdf + 120-day live audio)                   20 GB
live_media (28.8 MB per 2h call, 120-day retention)             20 GB
OS + 16 GB swap                                                 24 GB
ollama models (bge-m3 F16; drop gemma3:4b)                       6 GB
WAL + 7-day local archive (0.3-0.7 GB/day)                       5 GB
backup staging (Backup-Production.ps1:54-77 makes THREE
  transient copies: container /tmp -> host temp -> OneDrive)     44 GB
                                                              -------
24-month total                                                ~219 GB
```
Plus, as standing allocations the naive projection misses: free space **equal to the size of `source_crawl_runs`** for a `pg_repack`/`VACUUM FULL`, and restore-rehearsal scratch (the rehearsal must produce a *measured* RTO number, not an assumed one).

**Note on `minio`, corrected downward:** `storage/s3_client.py:80,91,103` — `upload_raw_html` / `upload_pdf` / `upload_screenshot` — have **zero callers repo-wide**. The only application uploads are alert `.docx`/`.pdf` (`app/skill_alerts.py:31`) and live audio (`workers/live_tasks.py:1097`). The consequence: **the entire fetched-content corpus is Postgres-resident and rides inside every `pg_dump`.**

---

### Per-service allocation table

Target topology: the 13 shipped services, with `celery_worker` split into 4 lanes and 3 new services (`pgbouncer`, `monitoring`, `edge`). **Steady-state RAM caps sum to 74.75 GB of 96 GB.** CPU quotas sum to 28.25 of 32 (CFS quotas cap runaways; they do not reserve, so mild oversubscription is correct).

| Service | `cpus` | `mem_limit` | Notes |
|---|---:|---:|---|
| **postgres** | 5.0 | **28g** | `command: postgres -c shared_buffers=16GB -c effective_cache_size=24GB -c work_mem=32MB -c maintenance_work_mem=4GB -c max_connections=400 -c max_locks_per_transaction=256 -c checkpoint_timeout=15min -c max_wal_size=8GB -c max_parallel_maintenance_workers=4`. **28g, not 12g:** under cgroup v2 (Docker default on Ubuntu 24.04) a container's page cache is charged to its *own* `memory.current`, so a page-cache "reservation" parked outside the postgres cgroup is unreachable and `effective_cache_size` would be a lie to the planner. The cap must contain shared_buffers + maintenance_work_mem + pooled backends + in-cgroup file cache. `maintenance_work_mem=4g` is separately load-bearing: it is an ~8-minute in-memory HNSW rebuild vs a 2.6-hour memory-constrained one at ~470k vectors — and that sits in the restore RTO critical path. Add `oom_score_adj: -900` / `PG_OOM_ADJUST_FILE`: killing any one backend makes the postmaster terminate all backends into crash recovery. |
| **celery_worker_crawl** *(new)* | 9.0 | 14g | prefork `--concurrency=16 --queues=crawl,crawl_low`, `shm_size: 1gb` (Chromium dies on Docker's 64 MB `/dev/shm`), `init: true`, `ulimits.core: 0`. Sized by Little's Law: 3,950 crawls/h × 15 s ÷ 3,600 = 16.5 concurrent. Honest RAM model: base ~600 MB + 16 × ~120 MB marginal Python + ~8 × ~400 MB live Chromium ≈ **5.7 GB**; the 14g cap is a deliberate 2.4× because the escalation rate is unmeasured. *(Resolves disagreement #4: 741 MB/slot is a 2,964 MB whole-cgroup peak ÷ 4 and double-counts COW-shared interpreter/module memory.)* **This is the only cap that should move when the escalation measurement lands** — the 18 GB of headroom exists to absorb 14g → 24g without new hardware. |
| **api** | 2.5 | 4g | Raise `--workers 2` → **4** (`docker-compose.yml:185`). 4 × ~350 MB + a ~350 MB `soffice`. **4g not 6g *only because* Chromium moves out** — `POST /articles/{id}/fetch-fulltext` (`app/api/articles.py:280-323`) must enqueue to `crawl_low`, and the auto-`useEffect` at `src/news/ArticlePage.tsx:72-85` must become a user gesture. Until then this is 6g and keeps `shm_size: 1gb`. Also cap the anyio threadpool to match the DB pool (40 threads chasing 30 connections today). |
| **ollama** | 1.5 | 4g | **Currently uncapped on both CPU and RAM** — `docker-compose.yml:383-389` has only `ulimits: core: 0`, the exact configuration behind the documented 695%-CPU incident. Add `OLLAMA_MAX_LOADED_MODELS=1`, `OLLAMA_NUM_PARALLEL=2`, `OLLAMA_KEEP_ALIVE=30m`. **Drop `ollama pull gemma3:4b`** from the `ollama-pull` entrypoint (`:394-402`) — it is pre-pulled today, so one AI-Settings click puts a 3.3 GB chat model in this container. |
| **celery_worker_pipeline** *(new)* | 1.5 | 4g | prefork `--concurrency=8 --queues=filter,enrich,dispatch`, **no `shm_size`**. Sized by the binding burst, not the average: the stranded sweep (`workers/enrich_tasks.py:602`, `limit=300`, every 15 min) = 300 × 15 s ÷ 900 s = **concurrency 5.0**, +50% retry headroom. Steady-state enrich need is only 0.5. Add a queued-task dedup guard to that sweep — it re-dispatches on `status=='processing' AND created_at < now-15min` with no existing-analysis short-circuit. |
| **live_worker_interim** | 1.5 | 3g | Raised from 2g (`:277`). Keep `--pool=threads --concurrency=12`. 5 concurrent Gemini-mode calls use 5 threads at ~250 MB + base + 1 GB shm; local work is only ffmpeg 5-min window cuts (~2 core-s each). The 1.5 vCPU exists for the collision case: 5 calls started on the hour cut ffmpeg in the same second. |
| **live_worker_final** | 1.0 | 3g | Raised from 2500m. **Raise `--concurrency` 1 → 3** (`:307`): at 1, five calls ending together serialise their windowed Gemini finals — a wall-clock problem, not CPU. Validate against Gemini rate limits first. |
| **monitoring** *(new)* | 1.0 | 3g | prometheus + grafana + alertmanager + node/cAdvisor/postgres/redis exporters. ~1.2 GB Prometheus (2,000 series @15s, 30d) + 400 MB Grafana + ~500 MB exporters. **Not optional and not the place to economise** — there is zero instrumentation in the codebase today, and on one box there is no second machine to observe from. Alert delivery must go to an **external** SMTP/webhook. |
| **freshrss** | 1.0 | 2g | ~3,051 subscriptions at tiered-20. `CRON_MIN 3,33` (`:374`). **Check FreshRSS's `limits.max_feeds` in its admin page before go-live** — it governs how many feeds each `actualize` run refreshes; if it is already capping at today's 452 BC feeds, publisher freshness is silently degraded *now* and would be catastrophic and invisible at 3,000+. Turn on `INGEST_NM_ENABLED` so the converged single-pull path (`workers/freshrss_fetch_tasks.py:506-714`, already scheduled at `celery_app.py:250-253`, self-gating off at `:537`) replaces N per-feed pulls of the same 500-entry window. |
| **celery_worker_feed** *(new)* | 1.0 | 2g | gevent or threads, **`--concurrency=48`**, one process. Feed fetches are >95% `time.sleep` (`pacing.py:66`, `:92`) and ~0 CPU. **~10× feed-lane capacity for ~2 GB** — 48 prefork children would be ~36 GB. Do **not** put Playwright work here. Verify `curl_cffi`/`httpx` behave under gevent monkey-patching before cutover, and gate on the `app/database.py:18-19` pool change first. |
| **redis** | 0.75 | 3g | `maxmemory 2500mb`, `maxmemory-policy noeviction` — an eviction policy would *silently delete queued Celery tasks*; noeviction fails loudly. Broker + result backend at ~226,000 tasks/day with `result_expires=24h`. Move results to a separate Redis DB or set `task_ignore_result` on `crawl_source`. Redis is also now on the critical path for every outbound request (the per-egress pacing buckets). |
| **celery_worker_ctgov** *(new)* | 0.75 | 2g | prefork `--concurrency=4 --queues=ctgov`. Isolated so CT.gov API backoff cannot occupy crawl or enrich slots. |
| **minio** | 0.5 | 1g | See the zero-callers note above; ~20 GB at 24 months. |
| **edge** *(new)* | 0.5 | 512m | Caddy (TLS, serves `/assets` + SPA index directly, gzip — `app/main.py:108-114` registers CORS only, and the catch-all at `:195-216` is a sync `def` burning a threadpool slot per deep link) **+ 4 × 3proxy/tinyproxy**, each bound to a distinct outgoing IPv4. **The proxies are not a detail:** Chromium has *no* source-address binding, so these are the browser tier's only route to a second egress identity, consumed via the `proxy=` argument already plumbed at `crawler/stealth_fetcher.py:190`. Without this line, 4 of the 5 purchased IPs are unreachable from the largest consumer of the publisher budget. |
| **pgbouncer** *(new)* | 0.25 | 256m | Transaction pooling, server pool ~60. Paired with cutting `app/database.py:18-19` to `pool_size=2 / max_overflow=3`. Caps server-side connections regardless of how far crawl concurrency rises and saves ~4–5 GB of backend RAM. |
| **celery_beat** | 0.25 | 512m | Schedule file on a volume, not `/tmp`. Turn on `use_feed_dispatchers` (`app/config.py:405`) so beat work is O(1) in indications — today BC_HRP, the flagship, has no beat of its own in the non-dispatcher path. **Soak it, do not flip it**; this flag has broken ingestion three ways before. |
| **flower** | 0.25 | 512m | Loopback-bound (`:350`). Keep it — at 15–20 indications it is the fastest way to see which queue is backing up. |
| *init (one-shot)* | *2.0* | *8g* | **Not in the steady-state sum** — runs before api/celery/live start (`service_completed_successfully` at `:216,245,294,328,342`) and draws from the 18.25 GB headroom. 8g is an explicitly **temporary bandage**: `scripts/backfill_feed_phase0.py:43-47` and `backfill_feed_category.py:34-39` (wired unconditionally at `docker-compose.yml:96-97` — verified) each materialise every feed article as full ORM entities in one unbounded list with no `yield_per`, and `Article` eagerly loads `cleaned_text` + `cleaned_text_en` (`app/models/article.py:87,93`) with no `deferred()`. ESTIMATE 4–7 GB of Python heap at ~460k articles. Because the chain is `&&`-joined, **an OOM here means init never exits 0 and the entire app tier fails to start.** Fix the scripts → drop this to 2g. |
| *ollama-pull (one-shot)* | *0.5* | *512m* | Transient. Trim `gemma3:4b` from its entrypoint. |
| **HEADROOM** | **3.75 vCPU** | **18.25 GB** | Named and reserved. On a fleet a spike spills to a neighbour; on one box, **headroom *is* the neighbour**. It is sized specifically to absorb the browser-escalation measurement coming back badly. |

---

## 4. THE CHANGE REGISTER

### BLOCKERS — 15–20 indications are impossible without these

| # | Change | Location | Effort | Unlocks |
|---|---|---|---|---|
| **B1** | **Split `celery_worker` into 4 lanes** (feed/gevent 48, crawl/prefork 16, pipeline/prefork 8, ctgov/prefork 4) | `docker-compose.yml:220-227` → 4 blocks; `task_routes` in `workers/celery_app.py:145-180` | 2–3 d | **Everything.** Today one 4-slot prefork pool serves six queues with `time.sleep()` inside the slots. Without this, every purchased core idles. ~10× feed capacity for ~2 GB. Precedent already in-file at `:268-272`. |
| **B2** | **Egress-aware pacing + real token bucket.** New `crawler/egress.py` (N identities from env, deterministic hash-by-`feed_key` picker); `key = f"pacing:rate:{scope}:{egress_id}"`; Redis Lua sliding window replacing INCR/sleep/DELETE; `PACING_MAX_PER_WINDOW`/`PACING_WINDOW_S` env-tunable; **fail CLOSED** when Redis is down | `crawler/pacing.py:79-93` | 3–4 d | Makes 5 IPs spendable. Today `pacing.py:82` collapses every identity into one budget and `:79-81` makes a Redis blip remove the only rate cap entirely. |
| **B3** | **Plumb egress through all four HTTP clients.** `httpx.HTTPTransport(local_address=IP)` for `feed_fetch_tasks.py:160` (a bare `httpx.get` today — **the Google RSS lane, the scarcest budget, has zero proxy plumbing**) and `rss_spider.py:143-149`; `curl_cffi` `interface=` for the tier-1 path; 4 local forward proxies for Chromium | as listed + `crawler/stealth_fetcher.py:190` | 1–4 d | The 1-vs-4-day spread hinges on whether scrapling's `Fetcher.get` forwards arbitrary kwargs to curl_cffi (§8). |
| **B4** | **`mem_limit` + `cpus` on all 13 services**, with `sum(mem_limit) + host < physical`; `oom_score_adj: -900` on postgres; `vm.swappiness=10`; 16 GB swap; do **not** set `oom_kill_disable` | `docker-compose.yml`, every service | 1 d | Converts a global OOM (which takes Postgres into crash recovery) into a bounded per-cgroup kill. **The single most likely way a one-VM deployment of this stack dies.** The compose file writes down this exact reasoning at `:263-264` and then applies it to 2 of 13. A finished patch already exists at `DOCS/vm-migration/artifacts/compose/docker-compose.prod.yml`. |
| **B5** | **Postgres connections:** pgbouncer (transaction mode) + `pool_size=2/max_overflow=3` + explicit `max_connections=400` | `app/database.py:15-22`; new service; postgres `command:` | 2–3 d | 30 is a pool *ceiling*, not an allocation — measured demand is ~2/child, which is why prod works today. But the ceiling at 16+8+4 crawl children + 4 api workers is ~1,050 against a default of 100. *(Resolves disagreement #3.)* The api tier is the real exposure: sync `def` endpoints on a 40-thread anyio pool can genuinely reach 30 each. **Do this before raising concurrency, not after.** |
| **B6** | **timescaledb-tune re-run on the new box.** Set `TS_TUNE_MEMORY`/`TS_TUNE_NUM_CPUS` or pass explicit GUCs via `command:` | `docker-compose.yml:2-23` (sets none) | 1 h | `timescale/timescaledb-ha:pg16` runs `timescaledb-tune` **only on an empty PGDATA**. The live conf in the current volume is stamped `timescaledb.last_tuned='2026-06-23'` with `shared_buffers=1946MB` — sized for the retired 7.75 GiB WSL VM. **Restore that volume onto 96 GB and Postgres keeps 1.9 GB and leaves ~90 GB unused.** |
| **B7** | **Fix the two init-chain full-corpus ORM rewrites** (`WHERE col IS NULL` guard + `yield_per` + periodic commits, or move out of the boot path) | `scripts/backfill_feed_phase0.py:43-47`, `scripts/backfill_feed_category.py:34-39`, wired at `docker-compose.yml:96-97` | 2–3 d | They gate **five** services. At ~460k articles this is 4–7 GB of Python heap in a container with no `mem_limit`; an OOM means the entire app tier never starts. |
| **B8** | **Track the 4 untracked skill packs + hard startup assertion** that `load_skills()` returns ≥ the registry-expected count | `git add skills/stemline-{clinical-data-readouts,conference-congress,partnerships-deals,social-media-alert}`; `app/skills_runtime.py:264-266` | 1 d | Verified: `docker-compose.yml:205,235,284,318` bind-mount `../skills`, `Dockerfile:183` `COPY . .` cannot reach outside the build context, and `skills_runtime.py:264-266` handles a missing dir by **logging a warning and returning `{}`**. A clean clone onto the new box comes up looking healthy and silently loses the four highest-value BC skills. |
| **B9** | **Make the init chain reproduce every live indication.** Replace the MASH/AUD/ALD literals with a scan of `scripts/indication_packs/<KEY>/`; add one `apply_indication_packs.py` step running the 8 existing idempotent loaders per pack; fold in the FreshRSS OPML import | `scripts/seed_therapy_areas.py:38-59` (verified: DEFAULTS = MASH, AUD, ALD only); `docker-compose.yml:56-168` | 1–1.5 wk | **A fresh boot on the new box reproduces exactly three indications. BC_HRP is absent in every form** — not the registry row, not the 179 vocab terms, not the 333 assets, not the 674 sources, not the 451 OPML feeds. The data is git-tracked; the loaders are not wired. This is the migration's largest single risk. |
| **B10** | **Seed the `ai_model_configs` `collation` row + assert at startup** | `app/config.py:99-100` (verified: `collation_provider="ollama"`, `collation_model="gemma3:4b"`); written only by a human PUT at `app/api/ai_settings.py:153` | 2 h | A fresh init or DR restore silently runs the **entire enrich lane on local CPU inference**. When it exceeds `_LLM_TIMEOUT_S=60` it falls into `_fallback_enrich` (`app/llm.py:615-617`), which returns `relevant: True` — so **the relevance gate stops firing and unfiltered articles flood every feed at priority 0.** A silent quality collapse that a 200-returning `/health` will not catch. |

### THROUGHPUT — raise the ceiling

| # | Change | Location | Effort | Unlocks |
|---|---|---|---|---|
| **T1** | Replace the O(N) `countdown=i*5` stagger with `jittered_offset`; add the missing due-check to `dispatch_rss_sources` | `workers/crawl_tasks.py:117,152,199`; `app/scheduling.py:156-162` (already exists) | 0.5 d | Removes the tick overrun entirely (O(1) by construction) and drops publisher-scope demand from ~1,109 to ~350 req/h. Also moots the "thousands of pending ETA messages in the broker" question. |
| **T2** | **OR-batch Google News queries** — group ~10 asset-only `KeywordRule`s per RSS query; re-attribute post-hoc via the existing `match_entry_to_rules` primitive at `query_builder.py:132` | `query_builder.feed_queries` | 3–5 d + 1-wk shadow A/B | **227 requests/sweep → ~25, a ~9× cut.** Turns 20-at-BC-depth google demand from 2,270 req/h into ~227 — fits on **one** identity. Cheaper and more durable than buying egress. Needs the A/B because Google News RSS returns ~100 items/feed. |
| **T3** | **Cut the browser-fallback rate.** Per-source `item_selector` in `scrapegraph_config`, migrate boilerplate-only sources to the RSS/FreshRSS lane, or mark them dead | `crawler/spiders/listing_spider.py:468-476` (verified: `if len(candidates) < min_links and res.tier == "http": stealth_fetch(url, force_browser=True)`) | large (~850 source rows) | **Highest ROI in the hardware dimension.** Takes BC-density-20 from ~29 sustained vCPU / ~95 GB peak to ~11 vCPU / ~40 GB — i.e. the same box serves the *uniform-BC-depth* case. Pure waste today: a browser render *plus* a full-page LLM extraction to produce nav menus. |
| **T4** | Reuse one browser per worker child instead of a cold `StealthyFetcher.fetch(...)` per fetch | `crawler/stealth_fetcher.py:173-204` | medium | Removes the 2–4 s cold launch from every browser crawl (~15–20% of crawl CPU). |
| **T5** | Turn on `INGEST_NM_ENABLED`; raise `_BATCH_SIZE` toward the Greader max of 1000; add a mark-read policy for unmatched entries | `workers/freshrss_fetch_tasks.py:537` (self-gates off), `:63`, `:297`, `:370-372` | 1 d + shadow week | Without it, 20 indications each pull the **same** 500-entry global window and each re-run 500 × N-rules of regex matching. With it, the pull happens once. |
| **T6** | Move alert generation off the request thread onto a dedicated Celery queue (concurrency 1–2) with poll/SSE | `app/api/article_alerts.py:405-420` (LLM + `skills_runtime.py:1505` `timeout=180`) | 2–3 d | Frees a uvicorn threadpool slot + a DB connection held for 30–180 s, at 128–170 renders/day against 80 total slots. |
| **T7** | Move the on-demand full-text fetch off uvicorn: enqueue to `crawl_low`, make the SPA call a user gesture | `app/api/articles.py:280-323`; `src/news/ArticlePage.tsx:72-85` | 1–2 d | Gets Chromium out of the API container (up to ~230 s and ~6 sequential launches per article open, auto-fired on every `word_count < 120` article). Lets `api` drop to 4g and lose `shm_size`. |
| **T8** | Raise `--workers 2 → 4`; align the anyio threadpool with the DB pool | `docker-compose.yml:185`; `app/database.py:18-19` | 1 h | 40 threads chasing 30 connections means the 31st concurrent request in a worker 500s on pool checkout. |
| **T9** | De-correlate the beat schedule: offset the 15-min stranded-enrich sweep off the `:00/:30` grid; per-session-jitter the live 5-min window boundaries | `workers/celery_app.py:302-305`, `:257-260`; `app/config.py:191` | 1 d | The worst-case burst is **clocked**, not statistical: the 30-min dispatch tick + the 15-min stranded sweep collide every other tick by construction. A crontab change substitutes for ~50% more CPU. |

### HYGIENE — cheap, and they bound the failure modes

| # | Change | Location | Effort |
|---|---|---|---|
| **H1** | TimescaleDB **compression + 180-day retention on `source_crawl_runs`** (`compress_segmentby='source_id'`, `compress_orderby='started_at DESC'`) | `workers/crawl_tasks.py:226-235` writes one row/attempt; pattern at `scripts/convert_llm_usage_hypertable.py:32` — verified the **only** retention policy in the repo | 0.5 d — takes ~9.4 GB/yr → ~0.4 GB steady state. **Do NOT put retention on `articles`/`raw_documents`**: the URL dedup key lives in `raw_documents` and `article_feeds` has no FK cascade. |
| **H2** | `set_chunk_time_interval('articles'/'raw_documents', INTERVAL '30 days')` | `alembic/versions/0001_initial_schema.py:98-102` (no `chunk_time_interval` passed) | 0.25 d — 24-month chunk relations 2,392 → ~552; per-query lock entries ~1,350 → ~288 |
| **H3** | Expression index `ON articles (feed_key, (coalesce(event_date, published_at)) DESC NULLS LAST)` | `app/api/feed.py:42`, `:360`; belongs in `scripts/add_phase0_indexes.py:31-46` | 1 h |
| **H4** | 60–90 s Redis cache on `/feed/home` (or collapse the loop into one grouped query) | `app/api/feed.py:391` — verified: `for ta in all_areas(db, enabled_only=True)` → 6–8 queries each + `alert_total` COUNT = **121–161 queries per home load at 20 indications**; `app/indications.py:163-165` is explicitly "NOT cached" | 1–2 d |
| **H5** | Missing GIN index on `article_ai_analysis.content_indications` | `app/entitlements.py:71` and `app/scope_gateway.py:49` both *claim* it exists | 15 min |
| **H6** | `logging: json-file, max-size 100m, max-file 3` on every service (or the daemon default); silence the `httpx` logger | zero log caps today; `httpx` emits one line per outbound request with no `getLogger("httpx").setLevel(WARNING)` anywhere | 1 h |
| **H7** | Isolated LibreOffice profile: `-env:UserInstallation=file:///tmp/lo_$$` at all 7 builders; salvage the `.docx` when only the PDF step times out | `skills/*/scripts/build_*.py`; `app/skills_runtime.py:1503-1509` | 0.5 d |
| **H8** | Either fix `dispatch_crawl_batch` (vocabulary + stagger + due-check) or **delete it** | `workers/crawl_tasks.py:30-37`, `:49-65` | 1 d / 10 min |
| **H9** | Replace the watchdog's `docker compose up -d` self-heal with `docker start` of the specific stopped containers | `Watch-Production.ps1:109` — the documented init-hang trap; can turn a 30 s blip into a 20-min outage | 1–2 d |
| **H10** | Make `live_max_disk_gb` **enforce** rather than log; decide a policy for shipped-event media | `app/config.py:132`; `workers/live_tasks.py:1379` deliberately never purges shipped media | 1 d |
| **H11** | Wire `record_llm_usage` at the `_chat()` chokepoint (needs `_chat` to return prompt/completion split, not a sum); fill in `_PRICE_PER_1K` for deepseek/claude/gemini | `app/llm.py:339-427`, `:396`; `app/llm_metering.py:20-25`; one non-test caller today (`workers/live_tasks.py:900-903`) | 1–2 d |
| **H12** | Move the corporate-catalyst drop-path call off the default `PROFILE_ALERT` onto an explicit cheap profile + daily cap | `app/catalyst_extract.py:95`; `app/llm.py:437` defaults `classify_json` to `PROFILE_ALERT` | 2 h — this is how the July 2026 "mystery spend" happened once already |
| **H13** | Raise `query_builder.py:102` `lru_cache(maxsize=2048)` → ≥32768 | distinct-term population is ~15,600 at 20 BC-density indications | 1 h |
| **H14** | Per-domain politeness limiter for concentrated targets (`ncbi` 3 req/s keyless, `openfda` 40/min) | port `crawler/middleware/ratelimit_middleware.py:44-58` into a Redis helper called from `listing_spider` — Scrapy is never run, so that middleware is dead code | 2 d |

---

## 5. THE STAGED PATH

You are at ~4 indications on an i5-1235U / 16 GB laptop with the Docker VM hard-capped at 7.75 GiB, against a measured worst-case simultaneous peak of ~8.9 GB. **You are already over budget.** Do not add indications on this hardware.

---

### Stage 0 — Make the migration safe *(2–3 weeks, on the laptop, before you buy anything)*

Nothing here needs the new box. Everything here makes the new box come up *correct* instead of silently wrong.

**Do:** B8 (skill packs) · B9 (init chain reproduces all indications) · B10 (seed the collation row) · B7 (init backfill scripts) · H1 (retention) · install measurement: a `tier` column on `source_crawl_runs`, per-source article yield, the Google ramp test on a throwaway IP.

**GATE — all four must be true:**
1. A clean `git clone` + fresh `init` on a scratch machine reproduces **all four current indications**, verified by row counts: `therapy_areas` = 4, `keyword_rules` ≈ 226 for BC_HRP, `sources` ≈ 943, FreshRSS subscriptions ≈ 477.
2. `load_skills()` returns 13 packs from a clean clone; the startup assertion fires if it does not.
3. One week of `source_crawl_runs.tier` data exists.
4. The Google ramp test has produced a number for `PACING_MAX_PER_WINDOW`.

**STOP metric:** if the fresh-init row counts do not match production, **do not migrate**. A box that boots to 3 indications and looks healthy is worse than no box.

---

### Stage 1 — Buy and cut over, code unchanged *(1 week)*

Buy the 32/96/1TB-mirror box. Restore, **re-run timescaledb-tune (B6)**, apply `mem_limit`/`cpus` everywhere (B4), add pgbouncer + `max_connections=400` (B5), cap the logs (H6), stand up monitoring + the external dead-man's-switch heartbeat.

**GATE:** production parity — feed counts, article/day, alert renders all match the laptop's last 7 days ±10%. Prometheus is scraping. A test alert reaches an external inbox with the box's network deliberately partitioned from itself.

**STOP metric:** `SHOW shared_buffers` returns anything under 16GB → B6 did not take, and ~90 GB of the purchase is unused.

> **Expect no throughput gain at this stage.** With `docker-compose.yml:226` unchanged you have a very fast version of today's four indications: 32 cores, 4 slots. That is expected and is not a reason to buy more hardware.

---

### Stage 2 — Lane split and throughput *(3–4 weeks)*

B1 (lane split) → T1 (jittered_offset + rss due-check) → T8 (uvicorn workers) → H2/H3/H4/H5 (Postgres + feed indexes) → T5 (`INGEST_NM_ENABLED`).

**GATE, measured over 7 days:**
- Listing lane sustains **≥3,000 crawls/hour** (from ~796/h measured today).
- Crawl-queue depth returns to ~0 within 10 minutes of each 30-min tick.
- `/feed/home` p95 **< 400 ms** at 4 indications.
- Zero `enrich_article` tasks aged >15 min (proving the stranded sweep is not looping).

**STOP metric:** if crawl-queue depth is monotonically increasing across ticks, the lane split did not land correctly — do not proceed. Second stop: `pg_stat_activity` count sustained above 250 means B5 was not applied.

---

### Stage 3 — Egress *(2 weeks)*

Provision the 4 secondary IPs → B2 (egress-aware pacing) → B3 (plumb all four clients + the 4 local forward proxies) → T2 (OR-batching, in shadow).

**GATE:** each of the 5 identities shows an **independent** rate budget in Redis (`KEYS pacing:rate:*` returns 5 keys per scope, not 1); the OR-batching shadow A/B shows **<5% URL-set loss** against the per-rule sweep over one week on BC_HRP.

**STOP metric:** 429/503 rate on the `google` scope above 1% of requests → `PACING_MAX_PER_WINDOW` is set above Google's real tolerance. Lower it and re-derive the identity count *before* onboarding anything.

---

### Stage 4 — 4 → 8 indications *(3–4 months, curation-bound)*

Add indications **one at a time**, each in shadow for 7–14 days before it becomes client-visible. Build the quality tooling in parallel: `is_shadow` on `article_feeds`; ORM models + a sampling task + an LLM judge for `feed_gold_label`/`feed_judge_label`/`feed_quality_scorecard` (the DDL is already in the init chain at `scripts/create_quality_tables.py:69,100` with **zero readers or writers**); a pre-activation Jaccard vocabulary-collision check writing to the dead `therapy_areas.discriminator_separability` column.

**GATE per indication:** shadow precision ≥ your stated threshold on the judge scorecard; Jaccard overlap against every live indication below threshold; per-feed daily volume within its own trailing baseline.

**STOP metrics:**
- Any live feed's daily processed-article count deviates >40% from its trailing 14-day baseline → a collision or a source-health collapse. Fix before adding #9.
- Crawl-lane utilisation >70% of the 16 crawl slots sustained → run T3 (browser cull) before adding more sources.
- Curation hours/month cross ~90 (i.e. >0.5 FTE) with no hire in progress → **stop adding indications**. §7.

---

### Stage 5 — 8 → 15–20 *(9–18 months, staffing-bound, not hardware-bound)*

Same per-indication gate. Revisit hardware only when the escalation-rate and per-source-yield data say to.

**Hardware STOP metric:** sustained crawl-lane CPU >22 vCPU **or** `celery_worker_crawl` RSS >12g → raise its cap into the 18 GB headroom first; only if *that* saturates do you resize the box (which is why free DIMM slots and a resizable socket are a purchase constraint).

---

## 6. WHAT ONE BOX COSTS YOU

**The honest statement:** the SPA, the API, the database, the crawler, the alert renderer and CI Scientists Live share one kernel, one page cache, one Docker daemon and one failure domain. This is not a capacity ceiling — no finding in seven investigations says the *work* does not fit. It is that an OOM in `celery_worker`, a full filesystem, or a Docker-engine failure takes the client-facing product down together with the crawler.

**This project's actual incident record is the argument:** three disk-fill outages (one hit 25 MB free and PANICked Postgres), one RAM-starvation incident, one total Docker-engine outage, and one duplicate-stack incident that drove 695% CPU and produced engine 500/502s. All of those, on a single-box deployment, are client-visible.

### Mitigations that genuinely work on one box — do all of them

| Mitigation | Covers | Cost |
|---|---|---|
| Hard `mem_limit` on all 13 services with `sum < physical` (B4) | Global OOM → bounded per-cgroup kill; Postgres never the victim | 1 day |
| `oom_score_adj: -900` on postgres | Postmaster survives even a mis-sized burst | 1 line |
| **NVMe mirror** | Single-device failure — the most probable hardware fault | ~$200 of the purchase |
| Separate LVM volumes per consumer + 20%-free alarm **per mount** | Disk-full → one degraded service, not a Postgres PANIC | 1 day |
| LVM/ZFS thin snapshots of PGDATA every 15–30 min, 24 h retained | Bad migration, bad deploy, accidental `DELETE` — the **far more likely** event | 2–3 days |
| Off-box WAL archiving (pgBackRest/wal-g) | **RPO** → minutes (from up to 24 h today) | 1 week |
| Blue/green of the stateless tier behind the local reverse proxy | Deploy downtime, incl. the init-chain gate | 1–2 weeks |
| External third-party dead-man's-switch heartbeat | **The one monitoring function a box structurally cannot perform for itself** — `Watch-Production.ps1` runs on the machine it watches | 1 hour |
| Quarterly **timed** restore rehearsal | Turns an assumed RTO into a measured one | 2 days/quarter |

### Failure scenarios to accept

1. **Total host loss.** Cloud VM with provider snapshots: 15–30 min RTO. Owned metal: **days**. *This single procurement choice moves the number by two orders of magnitude — decide it before anything else.*
2. **Postgres corruption.** 1.5–3 h RTO: restore + a 35-min-to-2.6-hour HNSW rebuild at 195k–470k vectors (`maintenance_work_mem=4g` is what puts you at the 8-minute end).
3. **Any Postgres/Redis/MinIO restart is a real outage.** Blue/green covers the app tier only; the stateful singletons remain singletons. Budget maintenance windows.
4. **No co-resident staging at peak.** Nothing in this sizing carves out a second full stack. Promote from a laptop or a CI runner — that is already the documented plan, and the 2026-07-17 duplicate-stack incident is the precedent for why.
5. **`live_worker_final` at concurrency 1** serialises post-call finals. Raise to 3; even then, five calls ending simultaneously queue.

---

## 7. THE HUMAN CEILING

**At 15–20 indications the binding constraint is not the box. It is roughly 1.5 FTE of steady-state curation plus 0.8–2.3 person-years of onboarding backlog — and that changes what you should buy.**

### The numbers

**Onboarding.** BC_HRP-grade production quality measures at **20–30 working days per indication**, of which 3–5% is automated. `scripts/bulk_onboard.py` — the tool that claims onboarding thousands of indications is routine — is 86 lines that create a registry row and a CT.gov query (`:44-56`). Against BC_HRP's real config (179 vocab terms, 333 assets, 674 sources, 451 OPML feeds, 74 trial acronyms), that is ~3–5% coverage.

```
Live today: 4 (1 BC-grade + 3 thin). New BC-grade needed for 20: 16.
  no tooling : 16 x 20..30 wd = 320-480 wd = 1.5-2.3 person-years
  with tooling (10-17.5 wd)  = 160-280 wd = 0.76-1.3 person-years
Elapsed, 2-person team, onboarding only, no tooling:
  320-480 wd / 2 = 160-240 wd = 8-11.5 calendar months
```

**Steady state, per indication per month:** source-health triage (674 × 3%/mo × 10 min) 3.4 h + asset/keyword drift 1.7 h + vocabulary 0.3 h + scope-gate false-positive triage 2.0 h + analyst feed QA 4.3 h = **11.7 h**.

```
n=20: 20 x 11.7 = 234 h/month = 1.46 FTE
n=15: 15 x 11.7 = 176 h/month = 1.10 FTE
today (n=4):     ~21 h/month = 0.13 FTE
```

**It does not converge.** A two-person team needs 8–11.5 calendar months for 16 indications *while doing nothing else* — and by the time they finish, steady-state maintenance is consuming 1.5 of the 2 people.

### Why this is a hardware decision

- **Do not buy the 48–96 vCPU / 128–192 GB machine.** It is sized for 20 indications uniformly at BC_HRP depth. You cannot staff that shape in under two years. Buy 32/96 with a resize path and spend the difference on the tooling and a curation hire.
- **The tooling has a measurable ROI.** ~13–18 developer-weeks of config/quality work cuts elapsed onboarding from 4–6 weeks to 2–3.5 weeks per indication — 0.7–1.0 person-years saved across 16 indications. It does **not** cut the 1.5–3 weeks of irreducible curation inside that.
- **Quality supervision is the item that scales worst.** At n=20 there are **C(20,2) = 190** pairwise vocabulary combinations sharing one term space, against **zero** automated detectors. Verified: `scripts/create_quality_tables.py:69,100` creates `feed_gold_label` and `feed_judge_label`; grep for them across `app/`, `workers/`, `crawler/` returns **zero hits**; there is no `is_shadow` column on `article_feeds`. The only indication-specific precision defence is `app/feed_scope.py:245-247` — verified to contain **exactly one entry**, `{"BC_HRP": bc_hrp_scope_verdict}` — 267 lines of hand-written Python baked into the image, so every edit rebuilds seven services. The documented MASH-in-BC leak was found by a human *after it shipped*, at n=4.

**Detection today is: a human reads the feed, or the client complains.** That mechanism does not survive n=20 on any hardware. The shadow lane + gold-label + judge scorecard pipeline is the only thing that replaces the 4.3 h/month manual read with a threshold alert — it is what makes quality scale with compute instead of headcount, and it is 4–6 weeks of work.

---

## 8. WHAT WE STILL DO NOT KNOW

Ranked by how much each would move the spec.

### 1. Google's actual per-identity tolerance for `news.google.com/rss/search`
**Why it matters:** `crawler/pacing.py:87`'s `count > 12` is a bare literal, and **every capacity number in both studies derives from it.** If the real threshold is ~12/60, the answer is 4 IPs at ~$8/mo. If it is 10× lower, it is 30–40 rotating identities and a **$500–2,000/mo** residential-proxy contract. *This is the largest financial and architectural fork in the plan.*
**Measure:** 1–2 days. Ramp request rate from a throwaway IP until 429/503; record the rate and the recovery time; set `PACING_MAX_PER_WINDOW` from data. **Do this before ordering anything.**

### 2. The browser-escalation rate on listing crawls
**Why it matters:** drives 49% of the sustained vCPU total. The difference between 16 and 48 vCPU, and between 64 and 128 GB. Currently a 50% ESTIMATE, and the two available data points do not conflict as cleanly as they appear — sources already set `force_browser` (305 of them) cannot "escalate," and boilerplate-only sources return ≥`min_links` junk candidates so they don't trigger `listing_spider.py:468-476` either. The rate is probably well below 93%.
**Measure:** add a `tier` column to `source_crawl_runs` (`workers/crawl_tasks.py:226-235` already writes one row per attempt and persists nothing about the tier), or count `stealth_fetcher.py:232`'s "escalating to browser" log line. **One week of data.**

### 3. Per-source article yield — is the listing lane productive or waste?
**Why it matters:** the seven investigations flatly contradict each other. The prior study attributes 2,224 of BC's 2,778 articles/7d (80%) to scraped sources; the operator's own record says ~93% of 912 scrapy sources extract only nav boilerplate and only 63 have *ever* produced a processed article, with the feed actually running on Google Alerts/News. **Both cannot be true.** If the memory note is right, the correct answer to more crawl demand is **culling sources**, not cores — only 147 of 943 were productive in 7 days.
**Measure:** one SQL join of `source_crawl_runs` against `articles` by `source_id` over 30 days. An afternoon. **Do it before ever buying more than 32 vCPU.**

### 4. FreshRSS's `limits.max_feeds`
**Why it matters:** governs how many feeds each `actualize` run refreshes. At today's 452 BC feeds this may already mean each feed is polled every ~2 h rather than twice an hour — **silently, and completely invisible from our side.** At ~3,051 feeds (tiered-20) or ~9,065 (BC depth) it would be catastrophic. Cores do not fix a single-process third-party cron.
**Measure:** one FreshRSS admin page. Ten minutes.

### 5. Does scrapling's `Fetcher.get` forward arbitrary kwargs to curl_cffi?
**Why it matters:** if yes, `interface=<local IP>` gives the tier-1 HTTP path per-identity egress for one line. If no, it needs a scrapling patch or a direct curl_cffi call re-implementing the `impersonate='chrome'` fingerprint. **The difference between 1 day and 4 days on B3.**
**Measure:** read the scrapling source in the built image, or one experiment. An hour.

### 6. Real median/p90 wall time of `enrich_article`, and of `crawl_source`
**Why it matters:** every concurrency number scales linearly with them. The 15 s blended enrich figure and the 15 s blended crawl figure are both ESTIMATES.
**Measure:** `article_ai_analysis.processing_time_ms` is persisted on every row (`workers/enrich_tasks.py:440`) — one `percentile_cont` query. `source_crawl_runs` has `started_at`/`finished_at` — same. Both are single SELECTs, blocked only by Docker being down in the analysis session.

### 7. `SHOW max_connections` / `shared_buffers` on the live image
**Why it matters:** `docker-compose.yml:2-23` sets no `command:` and the timescaledb-ha image is Patroni-derived with its own bootstrap. One reading measured 100; the conf inside the volume is `timescaledb-tune`-stamped at `shared_buffers=1946MB`. Both need confirming on the box you actually deploy.
**Measure:** `SHOW max_connections; SHOW shared_buffers; SHOW max_locks_per_transaction; SHOW maintenance_work_mem;`. Two minutes.

### 8. Does OR-batching lose Google News recall?
**Why it matters:** it is the change that would otherwise let 20 BC-depth indications run on **one** egress identity. Google News RSS returns ~100 items/feed; a 10-rule OR group with `when:1d` *should* stay under that — but "should" is not a measurement.
**Measure:** one-week shadow A/B on BC_HRP — batched queries alongside the current per-rule sweep, diff the URL sets.

### 9. pgvector version, and the real plan of the dedup query
**Why it matters:** iterative index scans (which would rescue the filtered HNSW search at `app/dedup.py:61-75`) landed in pgvector 0.8.0. If the image ships 0.7.x, the fix is a windowed query plus a partial index rather than a one-line `SET LOCAL`. And the two branches (HNSW with recall collapse vs. sequential scan) have very different remediations.
**Measure:** `SELECT extversion FROM pg_extension WHERE extname='vector';` and `EXPLAIN (ANALYZE, BUFFERS)` on the dedup query shape. Ten minutes.

### 10. Was `use_feed_dispatchers` ever ON in production?
**Why it matters:** it is read once at beat startup (`restart_required`) and defaults False at `app/config.py:405`. With it off, only 6 hardcoded MASH/AUD/ALD beats exist and **BC_HRP — the flagship — has no beat at all** in that path. This determines whether `/admin/scheduling/health` is currently meaningful, and it is the O(1)-in-indications beat path that 20 indications need.
**Measure:** read the running value; check `FeedFetchState` rows for BC_HRP. Minutes. But the *flip* needs a real soak — this flag has broken ingestion three ways before.

---

## APPENDIX: DISAGREEMENTS BETWEEN INVESTIGATIONS, RESOLVED

| Disagreement | Resolution |
|---|---|
| Listing lane at **196% of pool capacity** vs **83%** | **83%.** The naive `943 × 2/h` model ignores the `crawl_frequency_minutes` due-gate at `crawl_tasks.py:91-111` (verified present) and the 240/360/720-min cohorts. Measured: 515,847 runs / 27 days = **796 crawls/h** vs ~960 capacity. Same direction, usable magnitude. |
| Postgres needs **2,400 connections** vs **~16 measured** | **Both, correctly framed.** 30 is a pool *ceiling* (`app/database.py:18-19`), not an allocation; prefork children are single-threaded with 60/60 context-managed sessions, so measured demand is ~2/child — which is why prod works. But the ceiling at 28+ children is ~1,050 against a default of 100, and the api tier (sync `def` on a 40-thread anyio pool) genuinely can reach 30/worker. **Raise `max_connections` to 400 + pgbouncer as routine pre-flight sizing, not as a 15-20-indication blocker.** |
| **741 MB/slot** vs **110–125 MB/slot** | **Neither in isolation.** 741 MB is a 2,964 MB whole-cgroup peak ÷ 4 and double-counts COW-shared interpreter/module memory. Correct model: base ~600 MB + ~120 MB per additional Python child + ~400 MB per child *currently holding a Chromium*. 16 crawl slots at ~50% browser ≈ 5.7 GB — which is why a 14g cap is generous rather than arbitrary. |
| Logs **3–6 GB/day** vs **0.2–0.4 GB/day** | **0.2–0.4 GB/day.** Better evidenced: `crawl_source` emits no success-path log line, and no `CrawlerProcess` exists anywhere so Scrapy's per-run stats dump never fires. The `httpx` per-request line is ~40% of what remains. Immaterial either way — cap the logs, it is one line. |
| Google pacing is a **hard physical ceiling** vs **soft code** | **Soft, and mis-scoped — see §2.** The 12/60 is our own literal; the single-identity limit is `pacing.py:82`'s missing key dimension, not one-box architecture; the "6.3 indications" figure assumes every indication runs hot. The genuinely hard residue is *Google's real per-IP tolerance, which is unmeasured*, and the unshardable `gnewsdecoder` hop. |
| Dispatcher stagger **2.6× over** vs **2× over** | **~2× over** (~650–750 due sources × 5 s ≈ 55–63 min vs a 30-min tick). Mechanism confirmed, magnitude corrected. `dispatch_rss_sources` (no due-check) is the genuinely unbounded one. Moot after `jittered_offset`. |
| Listing lane **carries 80% of articles** vs **93% waste** | **UNRESOLVED — and it is measurement #3 in §8.** It does not change the box (buy 32 vCPU either way); it changes whether you would *ever* need 48–96. |

---

**Bottom line.** Buy 32 vCPU / 96 GB / 2×1 TB mirrored NVMe / 5 IPv4 — approximately $250–450/month dedicated, or $1,000–1,800/month cloud. But sequence it correctly: **Stage 0 first, on the laptop.** The box is the prerequisite, not the product. Deploy today's `docker-compose.yml` on it and you will own 32 idle cores, a 4-slot pool, and precisely the ceiling you have now.
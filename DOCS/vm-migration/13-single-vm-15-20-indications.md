# One VM for 15–20 Indications

**Date:** 2026-07-24
**Decision:** a **single VM** for 15–20 indications, crawling and full platform. No fleet.
**Evidence:** 57 agents, 0 errors. Seven code-verified investigations; **42 load-bearing claims adversarially verified, 30 refuted or narrowed**; four independent hardware specs scored by a 3-judge panel. Full detail: **[13a-full-analysis.md](13a-full-analysis.md)**.
**Confidence: medium** — the largest term in the CPU model (the crawl lane, 8.10 of 16.62 vCPU) rests on an unmeasured browser-render cost. §8 says what to measure.
**Supersedes:** [02](02-target-topology.md)'s Stage B/C/D fleet and [03](03-vm-sizing-and-cost.md)'s Stage A sizing. Docs 01, 04–12 still apply.

---

## 1. Verdict

**Yes — one VM can run 15–20 indications with full crawl and full platform, at *tiered* depth, after roughly 13–18 developer-weeks of changes. The hardware is the smaller half of this project.**

All seven dimensions returned `FITS_WITH_CODE_CHANGES` independently. **No hard single-box ceiling was found.**

| # | Condition | Why it is non-negotiable |
|---|---|---|
| **C1** | **Tiered depth.** 3–5 indications at BC_HRP's ~678-source density; the other 10–17 at 13–35% (~60–170 sources each). | 20 × BC depth = ~13,560 sources, ~19,520 listing crawls/h, ~81 concurrent Chromium slots → a 64–96 vCPU / 128–192 GB box *and* 4–5 saturated egress identities. Still one box, but a different purchase — and unstaffable (§7). |
| **C2** | **Split the single Celery pool into lanes.** | `docker-compose.yml:226` is a static `--concurrency=${CELERY_CONCURRENCY:-4}`. **A 32-core box runs exactly 4 slots.** Every purchased core idles until this ships. |
| **C3** | **4 additional IPv4 on the one NIC (5 total) *plus* the `pacing.py:82` key change.** | The Redis key has no egress dimension. **Buying IPs today buys literally nothing.** |
| **C4** | **`mem_limit` + `cpus` on every service**, with `sum(mem_limit) + host < physical RAM`. | 13 services; only 2 have `mem_limit`; **zero** have `cpus`. On one box an uncapped crawl burst OOM-kills the co-resident Postgres. |
| **C5** | **Postgres: explicit `max_connections`, pgbouncer, retention, and a timescaledb-tune re-run.** | See B6 below — this one silently wastes 90 GB of a 96 GB box. |
| **C6** | **~1.5 FTE steady-state curation + 0.8–2.3 person-years of onboarding backlog.** | §7. This, not hardware, is the real ceiling. |

### What one box genuinely cannot do

**(a) Survive its own total loss.** One kernel, one Postgres, one failure domain. Mitigations that genuinely work on one box: off-box WAL archiving (bounds RPO to minutes), LVM/ZFS snapshots every 15–30 min (near-instant rollback from the far likelier bad-deploy case), an **NVMe mirror** (removes the most probable hardware fault), and blue/green of the *stateless* tier behind a local proxy (removes deploy downtime, needs no second machine).

> **Decide this before anything else:** cloud VM with provider snapshots = **15–30 min RTO**. Owned metal in an office = **days**.

**(b) Beat a third party's per-identity rate limit with cores.** Bought with egress identities, not hardware. The residual unshardable piece is `gnewsdecoder` ([fetcher.py:99-110](../../pharma_ci/crawler/fetcher.py#L99-L110)) — no `proxy` or `interface` argument, permanently drawing on identity #1's budget. Its 30-day Redis cache keeps volume low.

---

## 2. The binding constraint is not what anyone thought

**It is one Celery prefork pool of 4 slots — with `time.sleep()` living inside those slots.**

```
docker-compose.yml:220-227
  celery_worker:
    command: celery -A workers.celery_app worker
             --concurrency=${CELERY_CONCURRENCY:-4}
             --queues=crawl,crawl_low,filter,enrich,dispatch,ctgov
```

No `--pool` flag → Celery's default **prefork** (OS processes). `.env` sets no override, so 4 is live. That one pool serves all six crawl-side queues, and [pacing.py:66,92](../../pharma_ci/crawler/pacing.py#L66) calls blocking `time.sleep()` *inside* a slot — so one 227-query BC_HRP Google sweep burns **23.4 minutes of an OS process doing nothing**. `QUEUE_CONCURRENCY` at [celery_app.py:84](../../pharma_ci/workers/celery_app.py#L84) is dead config nothing reads.

Everything else is downstream of this. It is also why buying a big machine first would have been wasted money.

### The prior study's "physical ceiling" — narrowed and reclassified

| Prior claim | Verified correction |
|---|---|
| 12 req/60 s is physical | **It is our own literal** (`count > 12`, unvalidated against Google's real tolerance). |
| One egress IP is architectural | It is a property of provisioning *and* of `pacing.py:82`. One VM carries 4–8 IPs. |
| Throughput pinned at 720–960 req/h | **The limiter is permissive.** `client.delete(key)` after the cooldown destroys the window instead of letting it expire, so throughput *grows* with concurrency. |
| Ceiling ≈ 6.3 indications | **Assumes every indication runs hot.** 20 *tiered* indications need ~480 google req/h against ~800 available. |
| Exceeding budget breaks ingestion | It slips cadence. [feed_fetch_tasks.py:183-194](../../pharma_ci/workers/feed_fetch_tasks.py#L183-L194) already aborts a sweep after 3 consecutive 429/503s. |

### ⚠️ And the scope that actually binds first is `publisher`, not `google`

New, and the reason my earlier interim note was incomplete: [rss_spider.py:135](../../pharma_ci/crawler/spiders/rss_spider.py#L135) paces on `scope="publisher"`, and `dispatch_rss_sources` ([crawl_tasks.py:138-148](../../pharma_ci/workers/crawl_tasks.py#L138-L148)) fires **every active RSS source every 30-minute tick with no `crawl_frequency_minutes` due-check** — while its sibling `dispatch_listing_sources` at `:91-111` *does* have one.

- publisher demand ≈ **1,109 req/h** vs ~800 available → **1.2–1.5× over on one identity**
- google demand ≈ **480 req/h** → comfortable

**Adding the missing due-check drops publisher to ~350 req/h. Half a day of work, and it is the single cheapest capacity win in this document.**

### The lane that costs the most produces almost nothing

**Only 63 of 912 scrapy sources have ever produced a processed article** — 0.06% yield — while the listing lane drives 75–90% of compute demand. Discovery actually runs on FreshRSS and Google News. Fixing this (T3) takes BC-density-20 from ~29 sustained vCPU / ~95 GB peak down to **~11 vCPU / ~40 GB** — the same box would then serve the *uniform BC-depth* case.

---

## 3. The specification — `PP-CI-ONEBOX-32/96/1000-NVMe`

| Dimension | Spec | Derivation |
|---|---|---|
| **vCPU** | **32** | Sustained 16.62 → +40% loading on the crawl term → 19.86 → ÷0.70 utilisation → 28.4 → next rung. |
| **RAM** | **96 GB** | `sum(mem_limit)` = 74.75 GB + 3 GB host = 77.75 GB ceiling, **18.25 GB (19%) unallocated**. Caps become *admission control*, so the global OOM killer can never arbitrate and Postgres can never be its victim. |
| **Disk** | **2 × 1 TB NVMe, mirrored** (ZFS mirror / mdadm RAID1) → 1 TB usable | 24-month projection ~219 GB. The mirror removes single-device failure — redundancy *on* one box, not a second box. |
| **Disk type** | ≥**20,000** sustained random-**read** IOPS, ≥5,000 random-write, ≥500 MB/s seq | Read floor set by the unwindowed pgvector dedup scan ([dedup.py:61-75](../../pharma_ci/app/dedup.py#L61-L75)) + 7-day chunk fan-out. Drops below 2,000 once both are fixed — **buy for the unfixed case.** ⚠️ **Explicitly not default cloud network storage:** AWS gp3 ships 3,000 IOPS / 125 MB/s. |
| **LVM** | docker 150G · PGDATA 300G · pg_wal 50G · minio 50G · live_media 150G · backup 150G · prometheus 40G · root 60G · **~50G unallocated in the VG** | Three disk-fill outages on record, one hitting 25 MB free and PANICking Postgres. Separate volumes turn a full filesystem into one degraded service instead of a total outage. |
| **Network** | Any **1 Gbps** NIC | 4 Mbps sustained tiered, peaks ~60 Mbps. **Do not buy 10 GbE.** |
| **Egress** | **5 public IPv4 on the one NIC**, ~$1–2/mo each | ~800 req/h per identity per scope. 5 identities ≈ 4,000 req/h, covering even 20-at-BC-depth (2,270 google + 3,193 publisher) with backfill margin. |
| **GPU** | **None** | `live_gemini_only=True` skips all local ASR; enrich is cloud DeepSeek; bge-m3 is 161 calls/day = 0.083 vCPU. |

**Procurement:** specify free DIMM slots to 256 GB and a family where 32 → 48 → 64 vCPU is a stop/resize/start. Having ruled out a fleet, growth must be a **resize path**, not a second purchase discovered in twelve months.

### Sustained vCPU

```
crawl listing lane (browser render + parse)   8.10   <- 49% of total, the big unknown
postgres (1.5 write + 1.5 interactive read)   3.00
api / uvicorn 4 workers (Chromium REMOVED)    1.50
monitoring (prom+grafana+cadvisor+exporters)  1.50
redis + minio + beat + flower                 1.00
freshrss sequential PHP cron (3,051 feeds)    0.70
live, 5 concurrent, Gemini mode (ffmpeg only) 0.50
fetch_full_text · ollama · enrich · alerts    0.32
                                            ------
SUSTAINED                                    16.62 → loaded 19.86 → /0.70 → PROVISION 32
```

**Falsifiable both ways:** browser-escalation ≤20% → ~40% headroom. At 90% → at its limit, and T3 becomes mandatory.

### 24-month disk (tiered-20, before retention)

postgres ~40 GB · docker images+cache 30 · logs+prometheus 30 · minio 20 · live_media 20 · OS+swap 24 · ollama 6 · WAL 5 · **backup staging 44** = **~219 GB**

> **MinIO corrected *downward*.** `upload_raw_html` / `upload_pdf` / `upload_screenshot` ([s3_client.py:80,91,103](../../pharma_ci/storage/s3_client.py#L80)) have **zero callers repo-wide**. Only alert `.docx`/`.pdf` and live audio are uploaded. This answers [03](03-vm-sizing-and-cost.md)'s open question — the 150 GB estimate there was ~7× too high. **But the consequence matters: the entire fetched corpus is Postgres-resident and rides inside every `pg_dump`.**

### Per-service allocation (19 services)

The 13 shipped services, with `celery_worker` split into **4 lanes** plus 3 new services. RAM caps sum to **74.75 of 96 GB**; CPU quotas 28.25 of 32.

| Service | cpus | mem | Note |
|---|---|---|---|
| `celery_worker_crawl` prefork ×16 | 9.0 | 14g | The box's main consumer. `shm_size: 1gb` mandatory. |
| `celery_worker_feed` **gevent ×48** | 1.0 | 2g | **NEW.** These tasks are >95% `time.sleep`. **~10× feed capacity for ~2 GB.** |
| `celery_worker_pipeline` prefork ×8 | 1.5 | 4g | filter/enrich/dispatch. Stops the dispatcher tick being starved by a 23-min sweep. |
| `celery_worker_ctgov` prefork ×4 | 0.75 | 2g | Isolated so CT.gov backoff can't occupy crawl slots. |
| `postgres` | 4.0 | 12g | `shared_buffers=8GB`, `effective_cache_size=28GB`, `max_connections=400`, `oom_score_adj -900`. |
| `pgbouncer` | 0.25 | 256m | **NEW, mandatory.** Transaction pooling, server pool 60. |
| `api` uvicorn ×4 | 2.5 | 4g | 4g **only if** Chromium moves out (T7); otherwise 6g + `shm_size`. |
| `ollama` | 1.5 | 4g | Cap bounds the documented 695%-CPU incident. **Drop `gemma3:4b` from `ollama-pull`.** |
| `monitoring` | 1.0 | 3g | **NEW, non-negotiable** — no second machine to observe from. |
| `live_worker_interim` / `_final` | 1.5 / 1.0 | 3g / 3g | Raise `_final` concurrency 1 → 3. **Keep `live_gemini_only=True`.** |
| `freshrss` | 1.0 | 2g | 3,051 subscriptions. ⚠️ verify `limits.max_feeds` (§8). |
| `redis` · `minio` · `beat` · `flower` | 0.75/0.5/0.25/0.25 | 3g/1g/512m/512m | Redis `maxmemory-policy noeviction` — eviction silently deletes queued tasks. |
| `3proxy` ×4 | 0.25 | 512m | **NEW.** Chromium has no source-address binding; it reaches its egress identity only via a local forward proxy. |
| `init` / `ollama-pull` *(boot only)* | 2.0 / 0.5 | 4g / 512m | 4g deliberately tight so B7 fails loudly instead of eating the box. |

---

## 4. Change register — 13–18 developer-weeks

### BLOCKERS

| # | Change | Effort | Unlocks |
|---|---|---|---|
| **B1** | Split `celery_worker` into 4 lanes | 2–3 d | **Everything.** Precedent already in-file at `:268-272`. |
| **B2** | Egress-aware pacing + Redis Lua token bucket; **fail closed** when Redis is down | 3–4 d | Makes the IPs spendable. Today a Redis blip removes the only rate cap entirely. |
| **B3** | Plumb egress through all four HTTP clients | 1–4 d | ⚠️ [feed_fetch_tasks.py:160](../../pharma_ci/workers/feed_fetch_tasks.py#L160) is a bare `httpx.get` — **the Google RSS lane, the scarcest budget, has zero proxy plumbing.** |
| **B4** | `mem_limit` + `cpus` on all 13; `oom_score_adj -900` on postgres | 1 d | **The single most likely way a one-VM deployment of this stack dies.** Patch exists at [artifacts/compose/docker-compose.prod.yml](artifacts/compose/docker-compose.prod.yml) — **resize it, it was sized for 32 GB.** |
| **B5** | pgbouncer + `pool_size=2/max_overflow=3` + `max_connections=400` | 2–3 d | ~1,050 requested vs default 100. **Before raising concurrency, not after.** |
| **B6** | **timescaledb-tune re-run on the new box** | 1 h | `timescaledb-tune` runs **only on empty PGDATA**. The current volume is stamped `last_tuned=2026-06-23`, `shared_buffers=1946MB` — sized for the retired 7.75 GiB WSL VM. **Restore it onto 96 GB and Postgres keeps 1.9 GB and leaves ~90 GB unused.** |
| **B7** | Fix the two init-chain full-corpus ORM rewrites | 2–3 d | They gate **five** services. 4–7 GB of Python heap in an uncapped container; an OOM means the app tier never starts. |
| **B8** | Track the 4 untracked skill packs + startup assertion | 1 d | `skills_runtime.py:264-266` handles a missing dir by **logging a warning and returning `{}`**. A clean clone comes up looking healthy and silently loses the four highest-value BC skills. |
| **B9** | Make the init chain reproduce every live indication | 1–1.5 wk | **A fresh boot reproduces exactly three indications. BC_HRP is absent in every form** — not the registry row, not 179 vocab terms, not 333 assets, not 674 sources, not 451 OPML feeds. The data is git-tracked; the loaders are not wired. **The migration's largest single risk.** |
| **B10** | Seed the `ai_model_configs` `collation` row + startup assert | 2 h | A fresh init runs the **entire enrich lane on local CPU inference**; on timeout `_fallback_enrich` returns `relevant: True`, so **the relevance gate stops firing and unfiltered articles flood every feed.** A 200-returning `/health` will not catch it. |

### THROUGHPUT

**T1** due-check + `jittered_offset` (0.5 d) — publisher 1,109 → 350 req/h · **T2** OR-batch Google queries (3–5 d + A/B) — **227 requests/sweep → ~25, a 9× cut**; 20-at-BC-depth fits on *one* identity · **T3** cut the browser-fallback rate (large) — **highest ROI**; ~29 vCPU → ~11 · **T4** reuse one browser per child · **T5** `INGEST_NM_ENABLED` · **T6** alerts off the request thread · **T7** full-text fetch off uvicorn · **T8** `--workers 4` · **T9** de-correlate the beat schedule — the worst-case burst is *clocked*, not statistical.

### HYGIENE (14 items, ~1 week total)

Compression + 180-day retention on `source_crawl_runs` (9.4 GB/yr → 0.4 GB; **not** on `articles`/`raw_documents` — the dedup key lives there and `article_feeds` has no FK cascade) · 30-day chunk intervals (2,392 → 552 relations) · the feed expression index · cache `/feed/home` (**121–161 queries per home load at 20 indications**) · the missing GIN index · log caps · isolated LibreOffice profiles · **fix or delete `dispatch_crawl_batch`** (it dispatches zero sources as written) · wire `record_llm_usage` · move the catalyst drop-path off `PROFILE_ALERT` — *how the July "mystery spend" happened once already*.

---

## 5. Staged path

You are at ~4 indications on a laptop already over its RAM budget. **Do not add indications on this hardware.**

| Stage | Duration | Gate to pass before proceeding |
|---|---|---|
| **0 — Make the migration safe** *(on the laptop, before buying)* | 2–3 wk | A clean clone + fresh init reproduces **all four** current indications by row count (`therapy_areas`=4, BC_HRP `keyword_rules`≈226, `sources`≈943, FreshRSS≈477); `load_skills()` returns 13; one week of tier data; the Google ramp test has produced a number. |
| **1 — Buy and cut over, code unchanged** | 1 wk | Health green 7 days; **B6 verified** (`show shared_buffers` = 8GB, not 1946MB). |
| **2 — Lane split + throughput** | 3–4 wk | Crawl queue drains inside its tick; browser-fallback < 20%. |
| **3 — Egress** | 2 wk | 429 rate < 1% at target request rate. |
| **4 — 4 → 8 indications** | 3–4 mo | **Curation-bound**, not hardware-bound. |
| **5 — 8 → 15–20** | 9–18 mo | **Staffing-bound.** |

**STOP metric at Stage 0:** if fresh-init row counts don't match production, **do not migrate**. A box that boots to 3 indications and looks healthy is worse than no box.

---

## 6–7. What one box costs you, and the real ceiling

**Blast radius:** RTO 1.5–3 h for a corruption event (including a 35 min–2.6 h HNSW rebuild at 195k–470k vectors), up to 24 h of lost ingestion without off-box WAL archiving. Mandatory: an **external** dead-man's-switch heartbeat — the one monitoring function this box structurally cannot perform for itself.

**The ceiling is human, not silicon:**

| | 15 indications | 20 indications |
|---|---|---|
| Steady-state curation | 176 h/mo | **234 h/mo ≈ 1.46 FTE** |
| Onboarding backlog | — | **0.8–2.3 person-years** |
| Tooling to halve that | — | 13–18 developer-weeks |

And there is **zero** automated collision detection for the 190 pairwise combinations at n=20: `feed_gold_label`, `feed_judge_label`, `feed_quality_scorecard` exist as DDL with **no readers or writers anywhere in the codebase**; `is_shadow` does not exist. BC_HRP's precision is 267 lines of image-baked Python whose edit rebuilds seven services — though ~68% of those regexes are indication-agnostic, so the marginal cost per new indication is ~36 lines, and an ungated indication still ingests and alerts at ~24% lower precision.

> **A 32 vCPU / 96 GB box running 4 indications is a waste.** Buy the box *and* fund the shadow lane, the collision check, and the onboarding tooling — or buy a smaller box.

---

## 8. Measure these before ordering

| # | Unknown | How | Why it matters |
|---|---|---|---|
| 1 | **Google's real per-identity tolerance** | Ramp from a throwaway IP until 429/503; record rate + recovery. **1–2 days.** | **The largest financial fork in the plan.** Near 12/60 → 5 IPs at ~$20–30/mo. If ~10× lower → 30–40 rotating identities, **$500–2,000/mo**. |
| 2 | **Browser-escalation rate on listing crawls** | Counter at [listing_spider.py:468-476](../../pharma_ci/crawler/spiders/listing_spider.py#L468-L476), one week | 49% of the vCPU model. ≤20% → 32 vCPU has 40% headroom. 90% → it's at its limit. |
| 3 | **Per-source article yield** | `tier` column on `source_crawl_runs`, one week | Decides whether ~850 scrapy sources are retired or fixed. |
| 4 | **FreshRSS `limits.max_feeds`** | Admin page, before go-live | At 3,051 subscriptions, a silent cap degrades publisher freshness invisibly. |
| 5 | Does scrapling's `Fetcher.get` forward kwargs to curl_cffi? | Read/try | B3 is 1 day if yes, 4 if no. |
| 6 | Real p50/p90 of `enrich_article` and `crawl_source` | Flower / task events | Validates the slot arithmetic. |

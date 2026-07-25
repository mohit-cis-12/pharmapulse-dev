# VM Sizing & Cost

**Date:** 2026-07-24
**Basis:** RAM and DB-growth figures are taken from [../scaling-10-indications/06-capacity-and-cost-plan.md](../scaling-10-indications/06-capacity-and-cost-plan.md), which derived them from live prod measurements in July 2026. Disk and image-size figures below are estimates from the Dockerfile and repo, labelled as such. Cost bands are provider-neutral ranges, **not quotes** — get quotes before committing budget.

---

## Stage A — the one VM that matters

This is the only sizing decision you have to get right now.

### Recommended: 8 vCPU / 32 GB RAM / 500 GB NVMe

| Resource | Spec | Why this number |
|---|---|---|
| **RAM** | **32 GB** | The capacity study's worst-case simultaneous peak today is ~8.9 GB (celery_worker 2.9 GB + Ollama ~1.5 GB + one live call's 4.5 GB reservation), rising to ~11 GB at 5 indications and ~14–19 GB at 10. The sum of recommended hard `mem_limit`s is ~15.5 GB today and ~21–25 GB at 10 indications. 32 GB covers the 10-indication *hard-cap sum* with headroom for page cache — which matters, because Postgres performance is mostly page cache. **16 GB is not enough; it is what you are leaving.** 64 GB if budget allows and you expect BC-density indications rather than thin ones. |
| **vCPU** | **8, desktop/server-class** | The current i5-1235U is a 2P+8E mobile part; the study documents a 695% CPU incident under local model inference. Ollama `bge-m3` embedding is the CPU hog, and it is on the critical path for dedup. 8 real cores (not 8 hyperthreads on 4) is the target. Any modern EPYC/Xeon/Ryzen cloud instance class qualifies. |
| **Disk** | **500 GB NVMe/SSD** | Breakdown below. Do **not** use spinning disk or a network-attached "standard" tier — Postgres WAL fsync latency is the whole database's throughput. |
| **Network** | ≥ 1 Gbps, unmetered or ≥ 5 TB/mo | Crawl egress is small (HTML/PDF), but the ~1 GB browser layer, image pulls, and off-box backups add up. |
| **OS** | **Ubuntu 24.04 LTS** | See [01](01-linux-compatibility-audit.md) §8. |
| **Architecture** | **x86-64 (`linux/amd64`)** | ARM is unvalidated for this image — see [01](01-linux-compatibility-audit.md) §2. |

### Disk budget (500 GB)

| Consumer | Estimate | Basis |
|---|---|---|
| Ubuntu + Docker engine | 15 GB | Standard. |
| **Docker images** | **~25 GB** | *Estimate.* The app image is large: ~1 GB scrapling browser layer, ~190 MB torch CPU wheel, LibreOffice Writer, Tesseract, ffmpeg, Node 22 + Claude CLI, plus base. Call it ~6–8 GB per tag. Docker keeps the old tag on rebuild, and 9 services share one image. Budget 3 tags + the 5 third-party images. |
| Docker build cache | 20 GB | **Cap this.** The project has already had a 20 GB builder-GC-policy disk-fill incident. Configure `builder.gc.defaultKeepStorage=20GB`. |
| **Postgres data** | **40 GB** | 428 MB today. Study projects ~5.5 GB at 10 tiered indications *with retention policies*, ~30–35 GB without. 40 GB covers the no-retention worst case; add a retention policy and you will never approach it. |
| **MinIO objects** | 150 GB | Raw HTML, PDFs, screenshots, generated `.docx`/`.pdf` alerts. Grows with article volume (~265k articles/year at 10 indications). Largest single unknown — see caveat. |
| `live_media` + `whisper_models` | 30 GB | Audio chunk staging (janitor GC'd daily, `live_tasks.py:1336`) + model cache. The API refuses new sessions below 2 GB free (`api/live_sessions.py:369`). |
| Ollama models (`bge-m3`, `gemma3:4b`) | 10 GB | Pulled once by the `ollama-pull` one-shot. |
| FreshRSS + Redis + logs | 10 GB | Logs need a cap — see [04](04-host-provisioning-runbook.md) §6. |
| Backup staging (local `pg_dump` before upload) | 20 GB | |
| **Free headroom** | **~180 GB** | Deliberate. Disk-full is this project's most frequent outage class (three separate incidents on record). Do not size this to 90% utilisation. |

> **Caveat on MinIO:** 150 GB is the least-grounded number here. The capacity study models the *database* carefully but does not project object-store growth. If you retain full raw HTML for all articles — and today 83% of articles are `filtered_out` rejects retained in full — object growth tracks article count directly. **Measure actual MinIO usage on the current box before finalising**: `docker exec pharma_ci-minio-1 du -sh /data`. If it is already tens of GB, scale this line up and prioritise an object-retention policy.

### Alternative: bare metal

A dedicated server (Hetzner AX-series, OVH, or similar) at 8–16 cores / 64 GB / 2×1 TB NVMe often costs **less** than an equivalent cloud VM and gives you real NVMe instead of network storage. The trade is no hypervisor-level snapshots and slower replacement if hardware dies. For a single-VM Stage A where the workload is disk- and RAM-hungry and traffic is low, bare metal is the better value — provided you have rehearsed restores ([06](06-data-migration-and-cutover.md) §6). Cloud VMs win at Stage C/D when you want to add and destroy machines quickly.

---

## Cost bands

**These are ranges, not quotes.** They assume x86-64, Linux, no support contract, and monthly (not spot/reserved) pricing. Currency: USD/month.

| Stage | Machines | Compute | Storage + egress | Backup target | **Total/mo** |
|---|---|---|---|---|---|
| **A** | 1 × (8/32/500) | $60–160 | included / $10–25 | $5–15 | **~$75–200** |
| **B** | 5 VMs (edge 2/4, app 4/8, worker 8/16, data 8/32, obj 4/8) | $200–450 | $30–70 | $10–25 | **~$240–545** |
| **C** | 10–12 VMs | $450–950 | $60–140 | $20–40 | **~$530–1,130** |
| **D** | 18–20 VMs | $800–1,800 | $120–280 | $40–80 | **~$960–2,160** |

**Bare-metal comparison for Stage A:** a Hetzner-class AX41/AX52 (6–8 cores, 64 GB, 2×512 GB–1 TB NVMe) sits around **$50–90/mo** — cheaper than the cloud band with double the RAM. This is the value pick if you can accept the reduced operational flexibility.

**What is not in these numbers:**
- **LLM API spend.** This is the dominant recurring cost and it is *unchanged by the migration* — same calls, same providers, different machine. The capacity study models it separately and identifies the ungoverned Opus `.docx` lane as ~82% of projected spend. Migrating to a VM does not help that; [09](09-security-hardening.md) §5 notes it should be capped regardless.
- **Cloudflare.** $0 for tunnels, DNS, and Access up to 50 users. A domain is ~$10/yr. Cloudflare Access beyond 50 seats, WAF custom rules, or R2 storage add cost.
- **Human time.** ~1–2 days to port the host layer, ~1 day to rehearse the migration, ~half a day for cutover.
- **The laptop.** It stays as staging and costs nothing new.

---

## Per-role sizing table (Stages B–D)

| Role | vCPU / RAM | Disk | Sizing driver | Notes |
|---|---|---|---|---|
| `ci-edge` | 2 / 4 | 40 GB | Network only | `cloudflared` is tiny. Two of these for tunnel redundancy at Stage C+. |
| `ci-app` | 4 / 8 | 60 GB | Concurrent HTTP + SPA serving | `uvicorn --workers 2` today. Scale workers to `2 × cores`. |
| `ci-worker` (general) | 8 / 16 | 100 GB | `celery_worker` peak (2.9 GB observed) × concurrency | Cap with `mem_limit`. Chromium needs `shm_size: 1gb`. |
| `ci-crawl` (shard) | 4 / 8 | 60 GB | Chromium instances × `shm_size` | **One public egress IP each** — this is the entire point of the role. Requires BC-1. |
| `ci-enrich` | 4 / 8 | 60 GB | LLM concurrency; mostly I/O-wait | Cheap to add. Scales with article volume, not source count. |
| `ci-sched` | 2 / 4 | 40 GB | Nothing | `celery_beat` singleton + the `dispatch`/`ctgov` low-concurrency lanes. Deliberately boring. |
| `ci-data` (Postgres) | 8–16 / **32–64** | **200–500 GB NVMe** | Page cache, then WAL fsync | Biggest RAM consumer at scale. Never share this box. `shared_buffers` ≈ 25% RAM, `effective_cache_size` ≈ 75%. |
| `ci-cache` (Redis) | 2 / 8 | 40 GB | Celery queue depth + pacing keys + live locks | Small, but **critical**: it is broker, pacing store, and lock manager. Losing it stops the fleet. |
| `ci-obj` (MinIO) | 4 / 8 | **500 GB–2 TB** | Article HTML/PDF/screenshot retention | Second-biggest disk. Set an object lifecycle policy early. |
| `ci-ml` (Ollama) | 4–8 / 8–16 | 60 GB | `bge-m3` resident ~1.5 GB + inference CPU | The 695%-CPU incident lived here. Consider a GPU instance only if embedding backlog becomes the bottleneck — measure first. |
| `ci-live` (pool) | 8 / 16 | 200 GB | `live_worker_interim` 2 GB + `live_worker_final` 2.5 GB + audio staging | `api` + both live workers **must be co-located** until BC-2 ships. One pool ≈ 4–5 concurrent calls (the stated requirement). |
| `ci-obs` | 4 / 8 | 200 GB | Metric + log retention | 30-day retention on 20 hosts. |
| `ci-backup` | 2 / 4 | **1–2 TB** | Full + incremental retention | Also runs the monthly restore rehearsal, which needs room for a full restore. |
| `ci-staging` | 8 / 32 | 300 GB | Mirrors prod's shape at lower volume | Stage D only; the laptop covers this until then. |

---

## What drives each number as indications grow

Useful for re-sizing later without re-reading the whole study.

| Resource | Scales with | Rate | Ceiling |
|---|---|---|---|
| Postgres disk | Article volume × retention policy | ~2.6 GB per 10 tiered indications/yr *with* retention; ~19 GB/yr for `source_crawl_runs` alone *without* | None practical. Retention policy is a one-line fix, do it. |
| MinIO disk | Article count × raw-body retention | Unmeasured — **go measure it** | Object lifecycle policy. |
| Worker RAM | Celery concurrency × per-task peak | Roughly linear | `mem_limit` per service. |
| Crawl throughput | **Egress IPs × 12 req/60 s** | Step function, one step per shard | Publisher/Google tolerance, not hardware. This is the real ceiling. |
| Enrich throughput | LLM provider rate limits | Linear in concurrency until the provider caps you | Provider quota, not CPU. |
| Embedding throughput | Ollama CPU cores | Linear | Add cores or a GPU. |
| Live concurrency | `live_worker_interim` threads (12) + RAM | ~4–5 concurrent calls per pool | Add pools, not threads. |
| LLM $ | Article volume × per-article calls | ~8.8–9× from 1 → 10 indications, per the capacity study | **Cost governance, not infrastructure.** More VMs make this worse, not better. |

---

## Sizing decision checklist

Before you buy anything, answer these five. Four have answers in this document; one you must measure.

1. **How many indications in 12 months, at what depth?** 10–15 *thin* is a different machine from 10–15 at BC_HRP depth. The capacity study's tiered baseline (≈3 hot + 7 thin) is what Stage A's 32 GB is sized against.
2. **How many concurrent live calls?** Memory records a 4–5 concurrent requirement. That is one `ci-live` pool, and at Stage A it is 4.5 GB of the 32.
3. **▶ What is MinIO actually using today?** `docker exec pharma_ci-minio-1 du -sh /data`. **Unanswered.** It is the biggest unknown in the disk budget.
4. **Cloud or bare metal?** Bare metal is ~2× the RAM per dollar for Stage A; cloud is better for Stage C/D elasticity. You can start bare metal and move — the whole stack is compose.
5. **What uptime do you owe anyone?** If the answer is a contractual number, Stage A single-VM is not sufficient and Stage D needs an HA design this plan does not contain. If the answer is "best effort, better than a laptop," Stage A is a large improvement on day one.

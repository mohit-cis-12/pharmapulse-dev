# Target VM Topology

**Date:** 2026-07-24
**Scope:** How the platform is laid out across VMs at each growth stage, what has to change in code before each stage is possible, and why the answer is "start with one VM."

---

## The design constraint nobody can engineer around

Before any topology: **crawl throughput against Google News is capped globally, in Redis, by a string.**

```python
# pharma_ci/crawler/pacing.py:82-93
key = f"pacing:rate:{scope}"          # scope ∈ {"google", "publisher", "freshrss", "ctgov"}
count = client.incr(key)
if count == 1: client.expire(key, 60)
if count > 12:
    time.sleep(random.uniform(30.0, 60.0))
    client.delete(key)
```

Four call sites use `scope="google"` (`crawler/fetcher.py:107,330`, `workers/feed_fetch_tasks.py:158`, `scripts/backfill_news.py:97`). Every worker process in the entire fleet increments **the same counter**, because they share one Redis.

**What this means for a 15–20 VM plan:** if you deploy ten crawler VMs, each with its own public egress IP, they will still collectively perform 12 Google requests per 60 seconds, then all ten will sleep. You will have bought ten machines and gained zero crawl throughput. The pacing scope must become egress-aware before horizontal crawler scale-out means anything. That is blocking change **BC-1** below, and it is roughly a one-line change plus a config plumb — cheap, but non-optional.

A second-order note on the same function: `time.sleep(30–60s)` blocks the whole worker process (prefork) or thread (threads pool). At 943 sources that is already the dominant cost in a crawl tick. A token-bucket that *schedules* rather than *sleeps* is the better long-term shape, but it is not required for Stage A–B and is listed as an improvement, not a blocker.

---

## Stage A — One production VM (ship this)

**Trigger: now.** This is the migration. Everything else is optional growth.

```
                     Internet
                        │
                        ▼
              ┌──────────────────────┐
              │  Cloudflare edge     │   TLS, WAF, Access policy, DNS
              │  app.ci-scientists…  │
              └──────────┬───────────┘
                         │ outbound tunnel only — no inbound ports
                         ▼
  ┌──────────────────────────────────────────────────────────┐
  │  ci-prod-01   Ubuntu 24.04 LTS   8 vCPU / 32 GB / 500 GB │
  │                                                          │
  │  systemd ──▶ cloudflared          (tunnel, restart=always)│
  │  systemd ──▶ docker-compose@ci-scientists                │
  │                                                          │
  │   ┌────────────────────────────────────────────────┐     │
  │   │ api (2 workers)      flower      freshrss      │     │
  │   │ celery_worker  crawl|crawl_low|filter|enrich|  │     │
  │   │                dispatch|ctgov                  │     │
  │   │ celery_beat  (singleton)                       │     │
  │   │ live_worker_interim (threads×12)               │     │
  │   │ live_worker_final   (prefork×1)                │     │
  │   │ postgres (timescaledb-ha:pg16 + pgvector)      │     │
  │   │ redis    minio    ollama (bge-m3)              │     │
  │   └────────────────────────────────────────────────┘     │
  │   volumes: postgres_data redis_data minio_data           │
  │            ollama_data live_media whisper_models         │
  │            freshrss_data freshrss_extensions             │
  └──────────────────────────────────────────────────────────┘
                         │ nightly
                         ▼
              off-box backup target (R2 / B2 / backup VM)
```

**Code changes required: none.** This is the same compose file, the same images, the same `.env` shape. Only the host layer changes.

**What you gain immediately:**
- The WSL2 7.75 GiB ceiling disappears. The sibling study's ranked-#1 blocker ("worst-case simultaneous peak ~8.9 GB against a 7.75 GiB ceiling — already over 100% today") is resolved by hardware, on day one, with no code change.
- Uptime stops depending on a laptop staying awake, on Docker Desktop surviving an EDR scan, and on a Windows user session being logged in.
- `restart: unless-stopped` under a systemd-managed Docker daemon means an unattended reboot brings everything back with nobody present.

**Recommended additions at Stage A** (small, high value, no topology change):
- `mem_limit` on `celery_worker` — it is uncapped today, with a documented 2,964 MB peak. On a native host with 32 GB this is far less dangerous than on WSL2, but an uncapped worker next to Postgres is still how you lose a database to the OOM killer. Set `mem_limit: 6g`.
- A `source_crawl_runs` retention policy — one TimescaleDB statement, and it is 33% of the DB today at ~19,100 rows/day with no retention.
- Bake `dist/` into the image and drop the `WEB_DIST` bind mount.

**Sizing, cost, and disk layout: [03-vm-sizing-and-cost.md](03-vm-sizing-and-cost.md).**

---

## Stage B — Tier split (3–5 VMs)

**Trigger:** any one of — database > 10 GB; `pg_dump` runtime > 10 min; API p95 latency degrading during crawl bursts; or you want the database on a machine you never rebuild.

```
   ci-edge-01 (2/4)          ci-app-01 (4/8)          ci-worker-01 (8/16)
   cloudflared          ───▶ api ×2, flower,     ◀──▶ celery_worker
                             freshrss                  celery_beat (singleton)
        │                        │  │                       │
        └────────────────────────┴──┴───────────────────────┘
                                 │  private network (10.x/16, WireGuard or VPC)
                    ┌────────────┴─────────────┐
                    ▼                          ▼
          ci-data-01 (8/32, NVMe)      ci-obj-01 (4/8, big disk)
          postgres + redis              minio + ollama
```

**Blocking changes: BC-2, BC-3, BC-4, BC-5** (see register below). This is the stage where the "everything is on localhost" assumptions stop holding, and it is a bigger jump than it looks:

- Postgres has **no host port published at all** today (`docker-compose.yml:12-15` — deliberate). Exposing it across VMs means a listener, `pg_hba.conf` rules, TLS, and a real password policy. None of that exists.
- Redis has **no password** and is bound to `127.0.0.1`. An unauthenticated Redis reachable on a private network is how machines get cryptomined. Redis AUTH + TLS or a WireGuard-only bind is mandatory.
- MinIO is `127.0.0.1`-bound. Same treatment.
- `live_media` — the api and both live workers share a **local Docker volume by filesystem**. Once `api` and `live_worker_*` are on different VMs, live capture breaks. Either keep them co-located (Stage B does; that is why `api` and the live workers are *not* split here) or complete BC-2.

**Design note:** Stage B deliberately keeps `api` + live workers together and keeps `celery_beat` on exactly one host. Do not be tempted to run beat on two VMs "for redundancy" — you will double every periodic task.

---

## Stage C — Parallel monitoring (8–12 VMs)

**Trigger:** indication #6–8, or the crawl dispatcher's per-tick stagger overruns its 30-minute budget badly enough to cause missed cycles. (The sibling study measures this as *already* over budget: 943 sources × 5 s stagger ≈ 79 min against a 30 min tick.)

This is the stage the phrase "parallel monitoring" actually names. It is where the fleet grows *because of indications*, not because of tiers.

```
                          Cloudflare
                               │
                       ci-edge-01 / -02      (2× cloudflared, tunnel HA)
                               │
                       ci-app-01 / -02       (api behind tunnel load-balance)
                               │
        ┌──────────────────────┼──────────────────────────────┐
        │                      │                              │
  crawl shard pool       enrich pool                    ctgov / dispatch
  ci-crawl-01..04        ci-enrich-01..02               ci-sched-01
  queue: crawl,crawl_low queue: enrich,filter           queue: ctgov,dispatch
  ★ own egress IP each   ★ LLM-bound, not net-bound     + celery_beat singleton
        │                      │                              │
        └──────────────────────┴──────────────────────────────┘
                               │
                    ci-data-01 (postgres, 16/64)
                    ci-cache-01 (redis)
                    ci-obj-01 (minio)  ci-ml-01 (ollama)
                               │
                    ci-live-01 (api-live + live_interim + live_final,
                                co-located, own live_media)
```

**Blocking changes: BC-1 is mandatory here.** Without egress-aware pacing, `ci-crawl-01..04` are four machines sharing one 12-req/60s budget.

### How the crawl shards actually parallelize

Two mechanisms, and they must be used together:

1. **Egress diversity.** Each crawl VM gets its own public IP (or its own outbound NAT / residential-proxy binding). The platform already has `PROXY_POOL_ENABLED`/`PROXY_POOL_URL` env vars, so a proxy-per-shard is an alternative to an IP-per-shard.
2. **Per-egress pacing scope (BC-1).** The scope key becomes `pacing:rate:{scope}:{EGRESS_ID}`, where `EGRESS_ID` is a per-VM env var. Four shards with distinct `EGRESS_ID`s get 4 × 12 req/60 s = 48 req/60 s against Google, which is the point of the exercise.

**Do this honestly:** more egress IPs hitting Google News faster is exactly the pattern rate-limiters are built to detect. Scale the shard count against observed 429/CAPTCHA rates, not against a spreadsheet. Start at 2 shards, measure, then add. The pacing constants (12/60s, 30–60s cooldown) were presumably tuned for a reason; per-shard they should stay at those values, not be raised.

### Sharding indications across pools

Two viable assignment strategies; pick one and write it down, because mixing them silently is how you get double-crawls.

| Strategy | How | Good for | Risk |
|---|---|---|---|
| **By queue** (recommended) | All shards consume the same `crawl` queue; Celery distributes tasks. Parallelism is opportunistic. | Simplicity. No config per indication. Naturally load-balances. | A single noisy indication can monopolize the pool. |
| **By indication group** | Dedicated queues (`crawl_onc`, `crawl_hep`, …), each shard bound to one. Requires `task_routes` changes and per-indication routing metadata. | Hard isolation; per-client SLAs; per-group blast radius. | More config, more places to get routing wrong, idle shards when a group is quiet. |

The sibling study's target architecture (`therapy_areas.source_tier_budget`, per-tier Google pacing scopes `google_hot`/`standard`/`longtail`) is a **third** shape — pacing scopes per *tier* rather than per *VM*. These compose: `pacing:rate:google_hot:{EGRESS_ID}` gives you both. If you implement BC-1, implement it as `{scope}:{egress_id}` so the tier work lands cleanly on top.

---

## Stage D — Full fleet (15–20 VMs)

**Trigger:** multi-client isolation requirements, 15+ indications, or a contractual uptime commitment that a single Postgres cannot meet.

At this size the additions are not more of the same workers — they are the things a real production estate needs and a single box let you skip:

| Role | Count | Why it appears only now |
|---|---|---|
| `ci-data-01/02` — Postgres primary + streaming replica | 2 | Single Postgres is the last SPOF. A replica also gives you a read target for heavy analytics and a fast failover path. |
| `ci-backup-01` — pgBackRest repository + monthly restore rehearsal | 1 | An untested backup is not a backup. This VM's job is to *restore* on a schedule and report. |
| `ci-obs-01` — Prometheus + Grafana + Loki/Alertmanager | 1 | At 15 VMs, `docker logs` on the right box is no longer a diagnostic strategy. See [10](10-observability-and-runbooks.md). |
| `ci-live-01/02` — live pools | 2 | Memory records a 4–5 **concurrent live call** requirement. Each pool is `api-live` + `live_interim` + `live_final` co-located on shared `live_media`. Two pools = call-level blast-radius isolation. |
| `ci-staging-01` — full staging stack | 1 | Once prod is a fleet, "staging is my laptop" stops being a faithful rehearsal. The laptop stays as *dev*; this becomes *staging*. |
| `ci-crawl-01..06` | 6 | Egress diversity, per BC-1. |
| `ci-enrich-01..03` | 3 | LLM-bound; scales with article volume, not source count. |
| `ci-edge-01/02`, `ci-app-01/02`, `ci-sched-01`, `ci-cache-01`, `ci-obj-01`, `ci-ml-01` | 8 | As Stage C. |

**Total: 20 VMs.** That is where the user's number lands naturally — but note that **six of those twenty exist for reliability and operations, not throughput**, and three (`ci-obs`, `ci-backup`, `ci-staging`) deliver no product capability at all. That is normal and correct for a production estate; it is worth being explicit that "20 VMs" is not "20× the capacity."

**Honest caveat on Stage D:** this plan does not design HA Postgres failover, multi-region, or a service mesh. Those are real projects. Stage D as described is "a well-run single-region estate," not "highly available." If the business needs an uptime SLA with a number in it, that is a separate design conversation — flagged in [11-risk-register.md](11-risk-register.md).

---

## Blocking-change register

Each of these must ship **before** the stage that needs it. Effort estimates are engineering judgement, not measured.

| ID | Change | Blocks | Effort | Notes |
|---|---|---|---|---|
| **BC-1** | **Egress-aware pacing scope.** `pacing:rate:{scope}` → `pacing:rate:{scope}:{EGRESS_ID}`, `EGRESS_ID` from env, defaulting to `"default"` so single-box behaviour is byte-identical. | Stage C | **~2 h** + soak | `crawler/pacing.py:82`. Highest leverage change in this document. Add the env var to `app/config.py` and thread it to the four `scope="google"` call sites. Backwards compatible by default. |
| **BC-2** | **`live_media` off local disk.** Move in-call chunk staging to MinIO/S3 (the code already has an S3 client, `storage/s3_client.py`) or an NFS/EFS mount. | Splitting `api` from `live_worker_*` | **~2–3 d** | `app/live/media.py:46` builds paths under `settings.live_media_dir`. The seam is small; the risk is that chunk append semantics differ on object storage — S3 has no append, so this likely becomes "one object per chunk." Needs care. |
| **BC-3** | **Bake host bind mounts into the image.** `TEMPLATES`, `skills`, `DOCS/files`, `dist` → `COPY` in the Dockerfile. | Any multi-VM stage | **~2 h** | Removes 4 bind mounts × N VMs of sync burden. Cost: template/skill edits then require a rebuild instead of taking effect live. Keep a bind-mount override for the staging laptop so the fast edit loop survives. |
| **BC-4** | **Redis AUTH + network policy.** `requirepass`, `REDIS_URL` with credentials, bind to the private interface only. | Stage B | **~1 h** | Redis is the celery broker *and* the pacing store *and* the live loop lock. An open Redis on a routable network is a critical exposure. |
| **BC-5** | **Postgres over the network with TLS.** Publish a port on the private interface, `pg_hba.conf` `hostssl` rules, server cert, `sslmode=verify-full` in `DATABASE_URL`. | Stage B | **~4 h** | Today there is deliberately no host port. Undoing that is the single riskiest step in Stage B. |
| **BC-6** | **`celery_beat` leader safety.** Either keep it a documented singleton (cheap) or adopt a lock-backed scheduler. | Stage B onward | **~1 h** (documented singleton) | The cheap option is a deploy-time assertion that exactly one `celery_beat` runs fleet-wide. Do this; do not attempt beat HA without a real leader election. |
| **BC-7** | **Init chain must not gate service start.** 112 scripts, ~10 min, with `depends_on: service_completed_successfully` on `api`, `celery_worker`, both live workers, and beat. | Reliable deploys anywhere | **~3 h** | Already caused a production blip. Split into a `migrate` step run explicitly by the deploy script *before* `up`, and drop the `depends_on` gate. Workaround shipped in [artifacts/scripts/deploy.sh](artifacts/scripts/deploy.sh); the real fix is compose surgery. |
| **BC-8** | **Secrets out of `.env` files.** | Stage B (3+ hosts) | **~1 d** | One `.env` per box does not scale to 20 and has no rotation story. SOPS+age (file-based, git-friendly, no server) is the lowest-ceremony option that actually works. See [09](09-security-hardening.md) §3. |
| **BC-9** | **`mem_limit` on every uncapped service.** `celery_worker` (2,964 MB observed peak), `api`, `postgres`, `redis`, `minio`, `ollama`, `freshrss`, `flower`. | Stage A (recommended) | **~30 min** | Only the two live workers have limits today. |

**BC-1, BC-3, BC-7, and BC-9 are worth doing before Stage A cutover** even though only BC-7 and BC-9 strictly help a single box — BC-1 and BC-3 are cheap and remove future migration friction.

---

## What this topology deliberately does *not* do

Stated so these read as decisions rather than oversights:

- **No Kubernetes.** The stack is eleven services with clear ownership and a strong single-box heritage. Compose + systemd on N VMs is operationally simpler and matches the team size. Revisit if the fleet passes ~20 VMs *and* someone owns cluster operations full-time.
- **No autoscaling.** Crawl load is scheduler-driven and predictable; LLM cost is the real variable, and it does not respond to more machines. Fixed capacity with headroom is cheaper and far easier to reason about.
- **No multi-region.** Cloudflare terminates globally; the origin does not need to. Adds latency benefits nobody has asked for and a data-consistency problem everybody would inherit.
- **No managed Postgres (RDS/Cloud SQL).** The image is `timescale/timescaledb-ha:pg16` and the schema depends on **both** TimescaleDB (hypertables for `source_crawl_runs`, `llm_usage`) **and** pgvector. Managed offerings that support both are limited and expensive. Self-hosting is the pragmatic call — but it is a real trade, and it is why `ci-backup-01` and rehearsed restores are non-negotiable at Stage D.

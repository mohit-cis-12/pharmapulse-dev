# Observability & Runbooks

**Date:** 2026-07-24
**Premise:** on a laptop you notice problems because you are sitting in front of it. On a server nobody is looking, so the system has to tell you. This document defines what it tells you, and what you do about each thing.

---

## 1. Stage A — the minimum that is actually sufficient

Do not install Prometheus on day one. For one VM, four things cover the realistic failure modes:

| Layer | Tool | What it catches |
|---|---|---|
| Liveness | `watchdog.sh` every 5 min ([artifacts/scripts/watchdog.sh](artifacts/scripts/watchdog.sh)) | API down, tunnel down |
| Resource | `ci-diskcheck` in the same script | Disk filling — this platform's most frequent outage class |
| Job failure | `OnFailure=ci-alert@%n.service` on every timer | Backup failed, prune failed |
| Ingestion | A daily "did anything arrive?" query | **The silent failure.** The stack is up, health is 200, and no articles have been ingested for 18 hours. |

That last one deserves emphasis. Every previous ingestion outage in this project's history — the starvation after the DeepSeek switch, the `article_feeds` missing-constraint bug where every membership write silently failed, the empty-embeddings dedup outage — was **invisible to a health check**. `/health` returns 200 the entire time. A liveness monitor would have reported green through all of them.

```sql
-- ci-freshness check, run daily; alert if either number is 0
SELECT count(*) AS articles_24h FROM articles WHERE created_at > now() - interval '24 hours';
SELECT count(*) AS memberships_24h FROM article_feeds WHERE created_at > now() - interval '24 hours';
```

---

## 2. Alert catalogue

Ordered by "wake someone up" down to "look at it Monday."

| # | Alert | Condition | Severity | Runbook |
|---|---|---|---|---|
| 1 | **API down** | `/health` != 200 for 2 consecutive checks (10 min) | 🔴 Page | §3.1 |
| 2 | **Tunnel down** | `systemctl is-active cloudflared` != active | 🔴 Page | §3.2 |
| 3 | **Disk > 85%** | `df /` or `/var/lib/docker` | 🔴 Page | §3.3 |
| 4 | **Postgres unhealthy** | `pg_isready` fails | 🔴 Page | §3.4 |
| 5 | **Backup failed** | `ci-backup.service` non-zero exit | 🟠 Same day | §3.5 |
| 6 | **No articles in 24 h** | freshness query = 0 | 🟠 Same day | §3.6 |
| 7 | **Celery queue depth > 5,000** | Flower / Redis `LLEN` | 🟠 Same day | §3.7 |
| 8 | **Memory > 90%** | `free` | 🟠 Same day | §3.8 |
| 9 | **Container restart loop** | restart count > 3 in 10 min | 🟠 Same day | §3.9 |
| 10 | **Beat not scheduling** | no beat log line in 30 min | 🟠 Same day | §3.10 |
| 11 | **LLM spend > cap** | `llm_usage` sum > monthly budget | 🟡 Review | §3.11 |
| 12 | **Restore rehearsal failed** | monthly job non-zero | 🟠 Same day | §3.12 |
| 13 | **Crawl error rate > 30%** | `source_crawl_runs` failure ratio | 🟡 Review | §3.13 |
| 14 | **Cert / tunnel warnings** | `journalctl -u cloudflared` | 🟡 Review | — |

Delivery: email via the existing `SMTP_*` credentials (what `Watch-Production.ps1` already used), or a Slack webhook. Send 🔴 to both.

---

## 3. Runbooks

### 3.1 API down
```bash
docker compose ps                       # is the container up?
docker compose logs --tail 200 api
docker stats --no-stream                # OOM? check MemUsage vs limit
dmesg | tail -50 | grep -i oom
```
- **Container exited** → `docker compose up -d api`, then read the logs for *why*.
- **Up but not answering** → almost always Postgres. Jump to §3.4.
- **OOM-killed** → §3.8.
- **Blank `AUTH_SECRET_KEY`** → the API refuses to start. Historically the most common cause of "it won't come up."
- **Recently deployed?** → roll back: `git checkout <prev-tag> && bash deploy.sh`.

### 3.2 Tunnel down
```bash
systemctl status cloudflared
journalctl -u cloudflared --since "30 min ago"
systemctl restart cloudflared
curl -fsS http://localhost:8000/health     # confirm the origin is fine
```
If the origin is healthy and the tunnel will not connect, check outbound UDP/7844 (QUIC). Force HTTP/2 in `/etc/cloudflared/config.yml` with `protocol: http2` as a fallback.

### 3.3 Disk > 85%
**This platform's most frequent outage.** Postgres PANICs on a full disk, and recovery from that is much worse than prevention.
```bash
df -h; ncdu /var/lib/docker
docker system df                                   # images / containers / volumes / cache
docker system prune -af --filter until=168h        # safe: only unused
docker builder prune -af                           # safe: build cache only
docker compose exec postgres du -sh /home/postgres/pgdata/data
docker compose exec minio du -sh /data
journalctl --vacuum-size=200M
```
- **Build cache is the usual culprit** — the 20 GB `defaultKeepStorage` cap in [04](04-host-provisioning-runbook.md) §4a exists for this.
- **`source_crawl_runs` is the DB culprit** — ~19,100 rows/day, no retention. Add the policy:
  ```sql
  SELECT add_retention_policy('source_crawl_runs', INTERVAL '90 days');
  ```
- **`live_media`** → `docker compose exec live_worker_final python -c "from workers.live_tasks import live_media_janitor; live_media_janitor.apply()"`.
- **Never** `docker system prune --volumes`. That deletes the database.

### 3.4 Postgres unhealthy
```bash
docker compose logs --tail 200 postgres
docker compose exec postgres pg_isready -U postgres -d pharma_ci
df -h                                     # full disk → PANIC. Fix disk FIRST.
docker compose exec postgres psql -U postgres -d pharma_ci \
  -c "select count(*) from pg_stat_activity;"
```
If it will not start, **do not delete the volume**. Read the logs; Postgres usually says exactly what it wants. Restore from backup only after you understand why.

### 3.5 Backup failed
```bash
journalctl -u ci-backup.service --since "1 day ago"
bash /opt/ci-scientists/DOCS/vm-migration/artifacts/scripts/backup.sh   # run by hand
```
Common: disk full (§3.3), object-store credentials expired, Postgres busy. **Do not let this ride** — two consecutive failures means your RPO is now 48 h and nobody noticed.

### 3.6 No articles in 24 h
The silent failure. Work down this list:
```bash
docker compose logs --since 24h celery_beat | tail -50    # is beat firing?
docker compose logs --since 24h celery_worker | grep -ciE "error|traceback"
docker compose exec redis redis-cli llen crawl            # queue depth
curl -fsS http://localhost:8081                           # FreshRSS up?
```
```sql
SELECT status, count(*) FROM articles
 WHERE created_at > now() - interval '48 hours' GROUP BY 1;
SELECT ok, count(*) FROM source_crawl_runs
 WHERE started_at > now() - interval '24 hours' GROUP BY 1;
```
- Beat silent → restart `celery_beat`.
- Queue deep, worker idle → worker lost its broker connection. Restart it.
- Crawls running but everything `filtered_out` → a relevance-gate or routing regression, not infrastructure. This is the class that produced the MASH-in-BC and BC_HRP starvation incidents.
- FreshRSS down or its API password wrong → publisher discovery stops while Google News keeps working, so volume drops without going to zero.

### 3.7 Queue depth > 5,000
```bash
for q in crawl crawl_low filter enrich dispatch ctgov live_interim live_final; do
  echo "$q: $(docker compose exec -T redis redis-cli llen $q)"
done
```
Deep `crawl` is usually **pacing**, not capacity: workers are sleeping 30–60 s in `maybe_macro_pause`. Adding concurrency will not help — see [02](02-target-topology.md). Deep `enrich` is LLM provider throttling. Check for 429s in the logs before touching concurrency.

### 3.8 Memory > 90%
```bash
free -h; docker stats --no-stream
dmesg | grep -i "killed process"
```
`celery_worker` is **uncapped** today with a 2,964 MB observed peak. Set `mem_limit: 6g` (BC-9). Ollama holds ~1.5 GB resident; a live call reserves 4.5 GB. If all three peak together you need the 32 GB from [03](03-vm-sizing-and-cost.md), not a config tweak.

### 3.9 Container restart loop
```bash
docker compose ps
docker inspect --format '{{.RestartCount}} {{.State.Error}}' $(docker compose ps -q api)
docker compose logs --tail 100 <service>
```
If it is `init`-related, you hit BC-7: `init` takes ~10 min and other services gate on it. Stop the loop, run `docker compose run --rm init` to completion, then start services with `--no-deps`.

### 3.10 Beat not scheduling
```bash
docker compose logs --tail 100 celery_beat
docker compose restart celery_beat
```
Beat's schedule file lives at `/tmp/celerybeat-schedule` **inside the container** — it does not survive a recreate, which is fine and intentional. **Confirm exactly one beat instance runs fleet-wide** (BC-6). Two beats = every periodic task fires twice = doubled crawl load and duplicate alerts.

### 3.11 LLM spend over cap
`llm_usage` currently records **0 rows in 30 days** — the ledger is not wired at most call sites, so this alert cannot fire until it is. Until then, provider dashboards are the only source of truth. See [09](09-security-hardening.md) §5.

### 3.12 Restore rehearsal failed
Treat as 🔴 in effect: your recovery path is unproven. Run [artifacts/scripts/restore-rehearsal.sh](artifacts/scripts/restore-rehearsal.sh) by hand, read the failure, fix it. A backup that will not restore is not a backup.

### 3.13 Crawl error rate > 30%
```sql
SELECT s.name, count(*) FILTER (WHERE NOT r.ok) AS fails, count(*) AS total
  FROM source_crawl_runs r JOIN sources s ON s.id = r.source_id
 WHERE r.started_at > now() - interval '24 hours'
 GROUP BY 1 HAVING count(*) FILTER (WHERE NOT r.ok) > 0
 ORDER BY 2 DESC LIMIT 20;
```
Concentrated in a few sources → those sources changed or blocked you. Broad → egress IP reputation, a proxy pool failure, or you raised the pacing rate. **A jump in errors right after adding a crawl shard is the shard's egress IP being rejected** — that is the signal to stop adding shards.

---

## 4. Stage C+ — real observability

Once the fleet passes ~5 VMs, per-host `docker logs` stops working as a strategy.

| Component | Choice | Notes |
|---|---|---|
| Metrics | Prometheus + `node_exporter` + `cadvisor` | 15 s scrape, 30 d retention. |
| Postgres metrics | `postgres_exporter` | Connections, cache hit ratio, replication lag, table growth. |
| Redis metrics | `redis_exporter` | **Queue depth per queue** — the single most useful platform metric. |
| Celery | Flower + `celery-exporter` | Task success/failure rates by task name. |
| Logs | Loki + Promtail | Cheaper than ELK, adequate here, and it queries by label. |
| Dashboards | Grafana | |
| Alerting | Alertmanager → email + Slack | |
| Uptime | An **external** check (UptimeRobot, Healthchecks.io) | Critical: an internal monitor cannot tell you the box is unreachable. |

**Application metrics worth adding** (none exist today — all of these would have caught a past incident):

| Metric | Would have caught |
|---|---|
| `articles_ingested_total{feed_key}` | The BC_HRP starvation, and the `article_feeds` silent-write bug |
| `crawl_runs_total{source,ok}` | The scrapy listing-extraction failure (~93% of 912 sources returning nav boilerplate) |
| `llm_calls_total{provider,model,profile}` + `llm_cost_usd` | The unattended Opus billing incident |
| `pacing_cooldowns_total{scope}` | Proves whether crawl slowness is pacing or capacity |
| `embedding_backlog` | The dedup outage (empty `article_embeddings`) |
| `live_sessions_active` / `live_finalize_duration_seconds` | The finalize hang |

---

## 5. Log retention

Docker's `json-file` driver with `max-size: 50m, max-file: 3` ([04](04-host-provisioning-runbook.md) §4a) caps each container at 150 MB. With ~11 services that is a 1.65 GB ceiling — bounded, which is the point.

`journalctl` needs its own cap:
```bash
sudo sed -i 's/^#SystemMaxUse=.*/SystemMaxUse=1G/' /etc/systemd/journald.conf
sudo systemctl restart systemd-journald
```

---

## 6. What "healthy" looks like

Baseline these on a good day so an anomaly is recognisable:

```bash
docker compose ps                      # 11 services Up, 0 restarting
free -h                                # < 60% used at idle
df -h /                                # < 60%
docker compose exec -T redis redis-cli llen crawl    # < 500 between ticks
curl -fsS localhost:8000/health        # 200, < 200 ms
```
```sql
SELECT count(*) FROM articles WHERE created_at > now() - interval '24 hours';   -- non-zero, stable day over day
SELECT count(*) FROM article_feeds WHERE created_at > now() - interval '24 hours';
```

Write the actual numbers from your first clean week into this section. A threshold you derived from your own system beats a number someone guessed.

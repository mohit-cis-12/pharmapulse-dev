# Data Migration & Cutover

**Date:** 2026-07-24
**Moving:** production from `C:\Dikshant\Platform\pharmapulse-ci v5` (Docker Desktop / WSL2) to `ci-prod-01` (Ubuntu 24.04).
**Data at risk:** ~428 MB Postgres + an unmeasured MinIO object store + FreshRSS subscription state.
**Principle:** the laptop stays fully intact and runnable until the VM has served real traffic for a week. Rollback is "start the laptop again," and it must remain true for that whole week.

---

## 1. What moves, what does not

The stack declares eight named volumes (`docker-compose.yml:404-413`). They are not equally precious.

| Volume | Contents | Migrate? | Method |
|---|---|---|---|
| `postgres_data` | **The database.** Articles, feeds, users, configs, encrypted provider keys, hypertables. | ✅ **Critical** | `pg_dump -Fc` → `pg_restore`, with the TimescaleDB pre/post-restore dance (§3). **Never a raw file copy.** |
| `minio_data` | Raw HTML, PDFs, screenshots, generated `.docx`/`.pdf` alerts. | ✅ **Critical** | `mc mirror` or `rclone sync` (§4). |
| `freshrss_data` | FreshRSS accounts, API password, subscriptions, read state. | ✅ **Worth it** | `tar` the volume (§5). Alternative: re-run first-run setup and re-import the OPML — loses read state, costs 10 minutes. |
| `freshrss_extensions` | FreshRSS extensions. | ⚪ Optional | Same `tar` pass; trivial size. |
| `ollama_data` | `bge-m3` + `gemma3:4b` model blobs (~10 GB). | ❌ **No** | The `ollama-pull` one-shot re-pulls them. Copying 10 GB to save a download is a poor trade. |
| `whisper_models` | Whisper model cache. | ❌ No | Re-downloads on first use. |
| `live_media` | In-call audio chunks, GC'd daily by `live_media_janitor`. | ❌ No | Transient by design. **But do not cut over during a live call.** |
| `redis_data` | Celery broker state, pacing counters, live locks, the 30-day Google-URL decoder cache. | ❌ No | Ephemeral. Losing the decoder cache means a few days of slightly more Google requests — acceptable. **Drain the queues before cutover** (§6) so nothing in flight is lost. |

Also not in any volume, and easy to forget:

- **`pharma_ci/.env`** — recreated on the VM by hand ([04](04-host-provisioning-runbook.md) §7), never copied. `ENCRYPTION_KEY`, `POSTGRES_*`, and `S3_*` must match or the restore is useless.
- **Host bind mounts** — `TEMPLATES/`, `skills/`, `DOCS/files/`, `dist/`. These come from the repo, except `dist/` which is gitignored and must be built.
- **`skills/`** — ⚠️ **four of the seven `stemline-*` packs are untracked in git** (per the sibling study). `git clone` on the VM will not bring them. See §2c.

---

## 2. Getting the code to the VM

### 2a. The problem

```
$ git ls-remote --heads origin
b724164...  refs/heads/backup/stash-2026-07-13
```

**There is no `main` on the remote.** The GitHub repo is a scrubbed snapshot; the working branches live only on this laptop. A `git clone` on the VM would produce a repository with no production code.

### 2b. Option A — push `main` (recommended)

Do this *before* provisioning. Verify no secrets are in the history first — the `.gitignore` covers `.env*`, but `Cloudflare.txt`, `DOCS/anthropic api key.txt`, and `DOCS/Deepseek api.txt` are **not** ignored and may already be committed:

```bash
# from the laptop, in the prod worktree
git log --all --oneline -- "Cloudflare.txt" "DOCS/anthropic api key.txt" "DOCS/Deepseek api.txt"
```

If that returns anything, the secrets are in git history and pushing publishes them. Rotate them ([09](09-security-hardening.md) §1), remove them from the tree, add them to `.gitignore`, and — if the repo is public — treat the history as burned and consider a fresh scrubbed snapshot instead.

Once clean:

```bash
git checkout main
git push origin main
```

Then on the VM: `git clone <url> /opt/ci-scientists && cd /opt/ci-scientists && git checkout main`.

**Why this path is preferred:** it fixes the CRLF hazard for free ([01](01-linux-compatibility-audit.md) §5a) and gives you a repeatable way to deploy every subsequent change.

### 2c. Option B — git bundle (no remote needed)

A bundle is a single file containing real git objects, so the checkout on the VM is a proper git checkout with LF endings:

```powershell
# laptop
git bundle create C:\temp\ci.bundle --all
scp C:\temp\ci.bundle ci@<vm>:/tmp/
```
```bash
# VM
git clone /tmp/ci.bundle /opt/ci-scientists
cd /opt/ci-scientists && git checkout main
git remote remove origin       # the bundle path is not a useful remote
```

### 2d. What `rsync`/`scp` of the folder costs you

Losing: LF normalisation (every `.sh` arrives with CRLF and fails as `bad interpreter: ^M`), and any executable bits (already zero in the index — see [01](01-linux-compatibility-audit.md) §5b). Gaining: the untracked files. **Use git for the code and a targeted `rsync` for the untracked bits**, not `rsync` for everything:

```bash
# untracked-but-needed content, after the git clone
rsync -av --no-perms "/c/Dikshant/Platform/pharmapulse-ci v5/skills/"  ci@<vm>:/opt/ci-scientists/skills/
rsync -av --no-perms "/c/Dikshant/Platform/pharmapulse-ci v5/TEMPLATES/" ci@<vm>:/opt/ci-scientists/TEMPLATES/
rsync -av --no-perms "/c/Dikshant/Platform/pharmapulse-ci v5/DOCS/files/" ci@<vm>:/opt/ci-scientists/DOCS/files/
```

Then **commit the untracked skill packs properly** — four untracked client skill packs on one laptop is a standing disaster-recovery gap that the migration is a good moment to close.

---

## 3. Postgres migration — with the TimescaleDB caveat

### The caveat

The image is `timescale/timescaledb-ha:pg16` and the schema uses **hypertables** (`source_crawl_runs`, `llm_usage` — `scripts/convert_llm_usage_hypertable.py`) plus **pgvector**. A plain `pg_dump`/`pg_restore` of a TimescaleDB database **does not work correctly** unless you wrap the restore in TimescaleDB's own pre/post hooks. Skipping them produces a restore that appears to succeed and leaves hypertable chunk metadata inconsistent.

### 3a. Dump (read-only on production)

```powershell
# laptop, prod stack running
docker exec pharma_ci-postgres-1 sh -c `
  "pg_dump -U postgres -Fc -f /tmp/prod.dump pharma_ci"
docker cp pharma_ci-postgres-1:/tmp/prod.dump C:\temp\prod.dump
```

Record the exact server version — the target must be **the same major version (16) or newer**:

```powershell
docker exec pharma_ci-postgres-1 psql -U postgres -d pharma_ci -c "select version();"
docker exec pharma_ci-postgres-1 psql -U postgres -d pharma_ci -c "select extname, extversion from pg_extension;"
```

Transfer and checksum both ends:

```powershell
Get-FileHash C:\temp\prod.dump -Algorithm SHA256
scp C:\temp\prod.dump ci@<vm>:/tmp/
```
```bash
sha256sum /tmp/prod.dump      # must match
```

### 3b. Restore

Bring up **only** Postgres on the VM, and let the init chain create the extensions first, so `timescaledb` and `vector` exist at the versions the dump expects:

```bash
cd /opt/ci-scientists/pharma_ci
docker compose up -d postgres
docker compose ps                       # wait for healthy
docker compose run --rm init            # ~10 min: alembic + 112 scripts
```

Then the TimescaleDB restore sequence:

```bash
docker cp /tmp/prod.dump pharma_ci-postgres-1:/tmp/prod.dump

# 1. Put TimescaleDB into restore mode
docker exec pharma_ci-postgres-1 psql -U postgres -d pharma_ci \
  -c "SELECT timescaledb_pre_restore();"

# 2. Restore. --clean --if-exists replaces the init-created schema with the real data.
docker exec pharma_ci-postgres-1 pg_restore -U postgres -d pharma_ci \
  --clean --if-exists --no-owner --no-privileges -j 4 /tmp/prod.dump

# 3. Leave restore mode (this RECONNECTS — it must be its own session)
docker exec pharma_ci-postgres-1 psql -U postgres -d pharma_ci \
  -c "SELECT timescaledb_post_restore();"

docker exec pharma_ci-postgres-1 psql -U postgres -d pharma_ci -c "ANALYZE;"
```

`pg_restore` will emit errors for objects it cannot drop and for extension ownership. Some are benign. **Capture the output and read it** — do not assume:

```bash
docker exec pharma_ci-postgres-1 pg_restore ... /tmp/prod.dump 2>&1 | tee /var/log/ci/restore.log
grep -iE "error|fatal" /var/log/ci/restore.log | grep -viE "does not exist|already exists" | head -50
```

### 3c. Verify the restore

Run the same queries on both boxes and diff. Do not proceed on "it looked fine."

```sql
SELECT count(*) FROM articles;                    -- expect ~17,462 as of the study
SELECT count(*) FROM article_feeds;               -- expect ~5,492
SELECT count(*) FROM sources;                     -- expect ~943
SELECT key, status FROM therapy_areas ORDER BY key;   -- expect 4 rows
SELECT count(*) FROM users;
SELECT pg_size_pretty(pg_database_size('pharma_ci'));
SELECT hypertable_name, count(*) FROM timescaledb_information.chunks GROUP BY 1;
SELECT count(*) FROM article_embeddings;
```

The hypertable-chunk query is the one that proves the TimescaleDB dance worked. If `timescaledb_information.chunks` is empty but `source_crawl_runs` has rows, the restore is broken — start over.

**Then prove the encryption key survived.** This is the subtlest failure mode: a wrong `ENCRYPTION_KEY` restores fine and only fails later, at the first LLM call, with a decryption error.

```bash
docker compose run --rm init python -c "
from app.crypto import decrypt
from app.db import SessionLocal
from sqlalchemy import text
s = SessionLocal()
rows = s.execute(text('select id, api_key from ai_model_configs where api_key is not null limit 3')).all()
for r in rows:
    print(r[0], 'OK' if decrypt(r[1]) else 'DECRYPT FAILED')
"
```

*(Adjust the import path to match `app/crypto.py`'s actual API — the point is to decrypt a stored key before cutover, not after.)*

---

## 4. MinIO object migration

**First, measure it** — this number is not recorded anywhere and it drives both the disk budget and the migration window:

```powershell
docker exec pharma_ci-minio-1 du -sh /data
docker exec pharma_ci-minio-1 sh -c "ls /data"     # bucket list
```

Buckets come from `.env`: `S3_BUCKET_RAW`, `S3_BUCKET_PDFS`, `S3_BUCKET_SCREENSHOTS`.

### Using `mc` (MinIO client)

```bash
# Laptop side, via SSH tunnel from the VM:  ssh -R 9000:localhost:9000 ci@<vm>
mc alias set src http://localhost:9000 $S3_ACCESS_KEY $S3_SECRET_KEY
mc alias set dst http://localhost:9000 $S3_ACCESS_KEY $S3_SECRET_KEY   # on the VM

mc mirror --overwrite --preserve src/pharma-raw    dst/pharma-raw
mc mirror --overwrite --preserve src/pharma-pdfs   dst/pharma-pdfs
mc mirror --overwrite --preserve src/pharma-shots  dst/pharma-shots
```

`mc mirror` is resumable and incremental — run it **days before** cutover for the bulk, then again during the window to catch the delta. That is the difference between a 20-minute cutover and a 3-hour one.

### Verify

```bash
for b in pharma-raw pharma-pdfs pharma-shots; do
  echo "$b: src=$(mc ls --recursive src/$b | wc -l) dst=$(mc ls --recursive dst/$b | wc -l)"
done
```

Counts must match. Then open a generated alert `.docx` from the app on the VM — an end-to-end proof that beats any count.

---

## 5. FreshRSS

```powershell
# laptop
docker run --rm -v pharma_ci_freshrss_data:/src -v C:\temp:/out alpine `
  tar czf /out/freshrss.tgz -C /src .
scp C:\temp\freshrss.tgz ci@<vm>:/tmp/
```
```bash
# VM — with the freshrss container STOPPED
docker compose stop freshrss
docker run --rm -v pharma_ci_freshrss_data:/dst -v /tmp:/in alpine \
  sh -c "rm -rf /dst/* && tar xzf /in/freshrss.tgz -C /dst"
docker compose start freshrss
```

Then confirm `FRESHRSS_API_USER` / `FRESHRSS_API_PASSWORD` in the VM's `.env` match the restored account, and `docker compose restart celery_worker celery_beat`.

**If this is fiddly, skip it.** Re-running first-run setup and importing `config/publisher_feeds.opml` takes ten minutes and costs only read-state history.

---

## 6. The cutover

### T-7 days — rehearsal

Do the whole thing once against a VM you are willing to destroy. **The rehearsal is the plan**; the real cutover should be boring because you have already done it.

- [ ] Provision per [04](04-host-provisioning-runbook.md)
- [ ] Restore DB + objects
- [ ] Run the app against restored data, click through every major screen
- [ ] Generate one client alert end to end (`.docx` + `.pdf`) — this exercises templates, skills, LibreOffice, fonts, and MinIO in one shot
- [ ] Start and finalize one live capture session — exercises HTTPS secure context, `live_media`, both live workers, ffmpeg, and Gemini
- [ ] Time every step. Write the numbers down. They become the cutover window.

### T-1 day

- [ ] Bulk `mc mirror` complete
- [ ] All credentials rotated ([09](09-security-hardening.md) §1)
- [ ] VM `.env` complete and verified CRLF-free
- [ ] Images built on the VM (`docker compose build` — 30–40 min, do not do this in the window)
- [ ] Named tunnel created, but DNS **still pointing at the laptop's tunnel**
- [ ] Notify users of the window

### T-0 — the window (~60–90 min)

```
 1. Announce start.
 2. Laptop: stop ingestion, let queues drain.
       docker compose stop celery_beat
       # watch Flower until crawl/enrich queues are empty (~5-15 min)
       docker compose stop celery_worker live_worker_interim live_worker_final
 3. Laptop: confirm no live session is active.  ← check before step 2 as well
 4. Laptop: final pg_dump.                                          [~2 min]
 5. Transfer + checksum.                                            [~5 min]
 6. VM: pre_restore → pg_restore → post_restore → ANALYZE.          [~10-20 min]
 7. VM: incremental mc mirror (delta only).                         [~5-15 min]
 8. VM: full stack up (deploy.sh).                                  [~5 min]
 9. VM: run the verification checklist (§3c, §4, [04] §12).         [~10 min]
10. Cloudflare: repoint app.ci-scientists.com DNS to the VM tunnel. [~2 min, ~1 min propagation]
11. Smoke test through the public hostname: login, feed, alert, live. [~10 min]
12. Laptop: stop the tunnel. LEAVE THE STACK AND DATA INTACT.
13. Announce done.
```

**Step 12 is the rollback plan.** Do not delete anything on the laptop.

### T+1 hour → T+7 days

- [ ] Watch `docker compose logs -f` for an hour. Errors here are cheap to fix; errors found on day three are not.
- [ ] Confirm celery beat is actually firing (`docker compose logs celery_beat`) and that new articles are arriving — a stack that is *up* but not *ingesting* is the failure mode to look for.
- [ ] Confirm the nightly backup timer fired and produced a file.
- [ ] **Day 2: restore the VM's own backup into staging.** Untested backups are not backups.
- [ ] Day 7: if clean, decommission the laptop's prod role and convert it to staging ([07](07-laptop-as-staging.md)).

---

## 7. Rollback

| When | Action | Data loss |
|---|---|---|
| During the window, before step 10 | Abandon. Restart the laptop's workers and tunnel. | **None.** |
| After step 10, same day | Repoint DNS to the laptop's tunnel, restart laptop workers. | Anything written on the VM since step 10 — minutes of articles. Acceptable. |
| Days later | Dump the VM, restore to the laptop, repoint DNS. Now a real migration in reverse. | None, if you dump first. |

**The rollback expires when the laptop's data is stale enough that reverting loses real work.** That is roughly 24–48 hours of ingestion. After that, forward-fix is the only option — which is why the T+1-hour and T+day-2 checks matter more than they feel like they should.

---

## 8. RPO / RTO — proposing targets

The sibling capacity study flags disaster-recovery targets as an **open question** with no chosen values. Undefined targets mean the backup design cannot be evaluated. Proposed, for you to accept or amend:

| Target | Proposed | Rationale | What it requires |
|---|---|---|---|
| **RPO** (max data loss) | **1 hour** | Ingestion is continuous but re-crawlable — a lost hour of articles is largely recoverable by re-fetching. Client-facing artifacts (alerts, live transcripts) are not, and those are low-volume. | WAL archiving every 5–15 min (pgBackRest), not nightly `pg_dump` alone. |
| **RTO** (max downtime) | **4 hours** | No contractual SLA exists today. 4 h covers "provision a replacement VM, restore, repoint DNS" with the images pre-built. | A rehearsed restore, a documented runbook, and images in a registry so you are not doing a 40-minute build during an outage. |
| **Backup retention** | 14 daily, 8 weekly, 6 monthly | Matches the existing `Backup-Production.ps1 -RetentionDays 14` default, extended for long-tail recovery. | ~3× the DB size in backup storage. Trivial at 5 GB. |
| **Restore rehearsal** | **Monthly, automated** | The only way an RTO number means anything. | [artifacts/scripts/restore-rehearsal.sh](artifacts/scripts/restore-rehearsal.sh) + a systemd timer. |

Today's actual posture is nightly full `pg_dump` to OneDrive, which is roughly **RPO 24 h / RTO unknown**. Moving to pgBackRest with WAL archiving is the single highest-value reliability change in this plan after the migration itself.

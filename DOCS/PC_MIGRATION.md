# Migrating Production to a New PC

> Moving the **live instance** — same data, same identity — to different hardware. This is
> different from [`TEAMMATE_ONBOARDING.md`](TEAMMATE_ONBOARDING.md), which sets up a fresh,
> independent copy: there, secrets are generated fresh and the DB starts empty. Here, you reuse
> every secret as-is and restore the real database, because the new PC is *becoming* the same
> instance, not a second one.

---

## 1. Prep the new PC (in parallel with step 2)

| Requirement | Notes |
|---|---|
| **Docker Desktop** (WSL2 backend) | Reboot after install |
| **Node.js 20 LTS + npm** | Frontend build only — backend is fully containerized |
| **Git** | |
| **16GB+ RAM, ~40GB free disk** | Same headroom as any full instance |

## 2. Take a final backup on the current PC

```powershell
.\Backup-Production.ps1
```

Writes `db-<timestamp>.dump` + `minio-<timestamp>.tgz` to OneDrive `CI-Backups`. It's read-only on
production. For the tightest cutover window, quiesce writes right before the final dump:

```powershell
docker compose -p pharma_ci stop celery_beat celery_worker
.\Backup-Production.ps1
```

## 3. Move the actual code — not a `git clone`

Copy the live working folder itself (external drive, network share, or `robocopy` over LAN) into a
**plain local folder** on the new PC, e.g. `C:\Dev\pharmapulse-ci\`.

- **Never** land it inside a OneDrive/Dropbox-synced path — Docker bind-mounts break against
  cloud-sync placeholder files. This has taken production down before.
- **Don't rely on `git clone`.** The GitHub mirror only ever has stale/scrubbed snapshots and the
  internal dev repo commonly runs ahead of it with real uncommitted work (`git status --short`
  before you migrate — if it's non-empty, a clone loses that work). Check what's actually on the
  remote first: `git ls-remote --heads origin`.
- Make sure `pharma_ci/.env` comes along — it's gitignored, so no git-based transfer includes it.

## 4. Secrets — reuse everything, change nothing

| Variable(s) | What to do |
|---|---|
| `AUTH_SECRET_KEY`, `ENCRYPTION_KEY` | **Must match exactly.** The restored DB holds provider secrets encrypted under the old `ENCRYPTION_KEY` — a fresh key breaks decryption of every stored key. |
| LLM keys, SMTP, Slack webhook, `CLOUDFLARE_TUNNEL_TOKEN` | Carry over unchanged — this is meant to be the one live instance, not a parallel one. |
| Admin login | Whatever's already in the restored `users` table. Nothing new to create. |

## 5. Bring up an empty stack (schema + volumes only)

```powershell
cd pharma_ci
docker compose up -d --build
docker compose ps       # init should show Exited (0)
```

## 6. Restore the real data over it

From the repo root on the new PC:

```powershell
.\Restore-Production.ps1 -DumpFile "<path>\db-<ts>.dump" -MinioFile "<path>\minio-<ts>.tgz" -Target production
```

Type `PRODUCTION`, then `yes`. The default `-Target` is `staging` — pass `production` explicitly.
The script already wraps the restore in `timescaledb_pre_restore()` / `timescaledb_post_restore()`,
so hypertable chunk metadata stays consistent.

## 7. Verify

```powershell
curl http://localhost:8000/health
curl http://localhost:8000/sources/stats/summary
curl http://localhost:8000/dashboard/stats
```

Log in with the **original** admin email/password. Spot-check article/source counts against the
old PC.

## 8. Frontend

```powershell
npm install
npm run dev          # or `npm run build` for a production bundle served by the API
```

## 9. Cut over public/team access — avoid running both at once

Starting `Start-Production.ps1` (or `Start-Public-Server.ps1`) on the new PC with the same
`CLOUDFLARE_TUNNEL_TOKEN` reconnects the same public URL from the new box. Stop the stack on the
old PC (`docker compose down` — **never** `down -v`) as part of the same cutover: two live copies
means two Celery Beats double-crawling every source and double-sending real alert emails/Slack
messages to the same recipients.

## 10. Re-point always-on automation to the new PC

Register on the new PC: `Setup-AutoStart.ps1`, `Setup-Watchdog.ps1`, `Setup-Backups.ps1`.
Unregister the equivalents on the old PC once the cutover is confirmed good.

## Gotchas

- `core.autocrlf=true` makes `git status` show line-ending noise — don't `git add -A` on reflex.
- Never `docker compose down -v` (deletes volumes/data).
- Modern Docker uses `docker compose` (space), not `docker-compose`.
- Seqrite/AV blocking the WSL2 vhdx looks like a generic Docker failure until you check AV logs.
- Build fails with no visible error: `docker compose build --no-cache --progress=plain`.
- If the new PC's RAM differs a lot from the old one: Postgres was tuned (`shared_buffers`, etc.)
  for the old box's memory by `timescaledb-tune`, and a volume-level restore doesn't retune it.
  Only worth checking (`SHOW shared_buffers;`) if the new hardware is meaningfully bigger/smaller.

## Where to go deeper

| Doc | Covers |
|---|---|
| [`TEAMMATE_ONBOARDING.md`](TEAMMATE_ONBOARDING.md) | Fresh, independent copy instead of a migration |
| [`BACKUP_RESTORE.md`](BACKUP_RESTORE.md) | Backup/restore mechanics in detail |
| [`../pharma_ci/RUN.md`](../pharma_ci/RUN.md) | Backend-only run/verify/troubleshoot steps |
| [`SECURITY.md`](SECURITY.md) | Secret rotation, encryption-at-rest details |

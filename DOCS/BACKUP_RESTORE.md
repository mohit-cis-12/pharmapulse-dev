# Backups & Restore

## What's backed up
- **Postgres database** (`db-<timestamp>.dump`, custom format) — all articles, alerts, users, intel.
- **MinIO object store** (`minio-<timestamp>.tgz`) — raw HTML, PDFs, screenshots, generated alert `.docx`.

Both are written **off this machine** into OneDrive: `…\OneDrive - ciscientists.com\CI-Backups\`.
Retention = 14 days (older ones are auto-pruned). A `backup.log` in that folder records each run.

## Automatic daily backup
Registered as the Scheduled Task **"CI Scientists - Daily Backup"** (default 02:30).

```powershell
.\Setup-Backups.ps1                 # register (run once)
.\Setup-Backups.ps1 -At 01:00       # different time
Start-ScheduledTask -TaskName 'CI Scientists - Daily Backup'   # run now to test
.\Setup-Backups.ps1 -Remove         # unregister
```

Run a backup by hand anytime:
```powershell
.\Backup-Production.ps1
```
It is **read-only on production** (a `pg_dump` snapshot + a read-only tar of the MinIO volume).

## Restore
> A backup you've never restored is only a hope. **Rehearse into staging first.**

**Rehearse (safe — writes only to staging):**
```powershell
.\Restore-Production.ps1 -DumpFile "<OneDrive>\CI-Backups\db-XXXX.dump" `
                         -MinioFile "<OneDrive>\CI-Backups\minio-XXXX.tgz"
# (Target defaults to staging.) Then check http://localhost:8001
```

**Real disaster recovery (overwrites PRODUCTION — needs the prod stack running):**
```powershell
.\Restore-Production.ps1 -DumpFile "<OneDrive>\CI-Backups\db-XXXX.dump" `
                         -MinioFile "<OneDrive>\CI-Backups\minio-XXXX.tgz" -Target production
# type PRODUCTION, then 'yes' to confirm. Then check http://localhost:8000
```

The restore stops the app containers, drops & recreates the DB, `pg_restore`s with the TimescaleDB
pre/post-restore steps, extracts the MinIO archive back into the volume, and restarts.

## If the whole PC is lost
1. Install Docker Desktop + Node + this repo on a new machine.
2. Bring the stack up once (`Start-Production.ps1`) so the empty volumes + schema exist.
3. `Restore-Production.ps1 -Target production` with the latest `db-*.dump` (+ `minio-*.tgz`) from OneDrive.

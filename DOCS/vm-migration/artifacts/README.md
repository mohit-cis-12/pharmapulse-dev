# Artifacts

Runnable replacements for the Windows host layer, plus the config files referenced by the plan docs.

**Read every script before running it.** They are written to be readable and to be edited — paths, hostnames, and bucket names are placeholders marked `REPLACE_ME`.

**Invoke scripts as `bash script.sh`**, not `./script.sh`. No file in this repository has a tracked executable bit ([../01-linux-compatibility-audit.md](../01-linux-compatibility-audit.md) §5b), so `./` will fail on a fresh clone until you `chmod +x` them.

Every script starts with `set -euo pipefail` and exits non-zero on failure, so systemd's `OnFailure=` actually fires.

## Contents

| Path | Purpose | Replaces |
|---|---|---|
| `bootstrap-ubuntu.sh` | One-shot host provisioning: OS baseline, user, firewall, Docker, directories. | Manual steps 1–5 of [04](../04-host-provisioning-runbook.md) |
| `gitattributes.template` | Copy to repo root as `.gitattributes`. Fixes the CRLF hazard permanently. | — |
| `compose/env.prod.template` | Production `.env` skeleton, annotated. Fill in on the VM. | `pharma_ci/.env` |
| `compose/docker-compose.prod.yml` | Compose **override** — memory limits, log caps, `no-new-privileges`. Additive; does not replace the base file. | — |
| `compose/Dockerfile.web-baked` | Multi-stage build that bakes the SPA and the host-mounted dirs into the image (BC-3). | The `WEB_DIST` bind mount |
| `cloudflared/config.yml` | Named-tunnel ingress config. | `Start-Public-Server.ps1` tunnel section |
| `systemd/ci-scientists.service` | Stack up at boot, ordered after Docker. | `Setup-AutoStart.ps1` |
| `systemd/ci-backup.{service,timer}` | Nightly backup at 02:30. | `Setup-Backups.ps1` |
| `systemd/ci-watchdog.{service,timer}` | Health check every 5 min. | `Setup-Watchdog.ps1` |
| `systemd/ci-docker-prune.{service,timer}` | Weekly image/cache prune — the disk-fill guard. | — |
| `systemd/ci-restore-rehearsal.{service,timer}` | Monthly automated proof that backups restore. | — (new) |
| `systemd/ci-alert@.service` | `OnFailure=` handler for every unit above. | `Watch-Production.ps1` email path |
| `scripts/alert.sh` | The alert-delivery implementation (email + Slack) behind `ci-alert@`. | `Watch-Production.ps1` email path |
| `scripts/deploy.sh` | Pull → backup → build → init → restart → health. Refuses to proceed if the backup fails. | `Start-Public-Server.ps1`, `Promote-StagingToProduction.ps1` |
| `scripts/health.sh` | Full verification sweep. Read-only, safe any time. | `Watch-Production.ps1` check half |
| `scripts/backup.sh` | `pg_dump` + MinIO mirror → object storage, with retention and a restore-verify. | `Backup-Production.ps1` |
| `scripts/restore.sh` | Restore a backup **with the TimescaleDB pre/post-restore sequence**. | `Restore-Production.ps1` |
| `scripts/restore-rehearsal.sh` | Monthly automated proof that the backups restore. | — (new) |
| `scripts/watchdog.sh` | Health check + one gentle self-heal + de-duped alert. | `Watch-Production.ps1` |
| `scripts/clone-prod-to-local.sh` | Pull prod data down to the staging laptop **and scrub it**. | `Clone-ProdToStaging.ps1` |
| `scripts/rotate-secret.sh` | Swap one `.env` value and recreate the affected services. | `Rotate-Secret.ps1` |

## Conventions

- Repo root on the VM: `/opt/ci-scientists`
- Compose dir: `/opt/ci-scientists/pharma_ci`
- Compose project: `pharma_ci` (pinned via `COMPOSE_PROJECT_NAME` — load-bearing, it names the volumes)
- Service user: `ci`
- Backups: `/var/backups/ci` locally, mirrored to object storage
- Logs: `/var/log/ci`
- Config for the scripts: `/etc/ci/ci.conf` (sourced by each; see `scripts/deploy.sh` header)

## Before first use

1. Copy this directory to the VM (it arrives with the repo clone).
2. Create `/etc/ci/ci.conf` — every script sources it. Minimum contents:
   ```sh
   ALERT_EMAIL=ops@example.com
   SLACK_WEBHOOK=
   REMOTE_ALIAS=b2                     # an `mc alias` or `rclone` remote you configured
   REMOTE_BUCKET=ci-backups
   MINIO_BUCKETS="pharma-raw pharma-pdfs pharma-shots"
   PUBLIC_URL=https://app.ci-scientists.com
   ```
   `sudo chmod 640 /etc/ci/ci.conf && sudo chown root:ci /etc/ci/ci.conf`
3. `bash -n scripts/*.sh` — syntax check everything before you trust it. (All ten pass as shipped.)
4. Run `scripts/backup.sh` by hand and confirm it produces a **verified** file before enabling the timer.
5. **Prove the alert path**: `sudo systemctl start ci-alert@test.service`, then confirm the message actually arrived. An alerting path you have never watched deliver is not an alerting path.

## Validation status

As shipped, in this repo:

- All 10 shell scripts pass `bash -n`.
- `compose/docker-compose.prod.yml` merges cleanly with the real `pharma_ci/docker-compose.yml` (`docker compose -f ... -f ... config` succeeds).
- Nothing here has been executed on an actual Ubuntu VM — that is Phase 1 of [../12-phased-execution-plan.md](../12-phased-execution-plan.md). Treat these as reviewed drafts, not battle-tested tooling.

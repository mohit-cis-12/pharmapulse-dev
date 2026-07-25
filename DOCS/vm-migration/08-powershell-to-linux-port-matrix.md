# PowerShell → Linux Port Matrix

**Date:** 2026-07-24
**Subject:** the 15 `.ps1` scripts at the repo root — the entire Windows-bound surface of the platform.
**Verdict:** 6 need real replacements, 4 disappear into systemd, 3 stay on the laptop, 2 are deleted.

Replacements live in [artifacts/scripts/](artifacts/scripts/) and [artifacts/systemd/](artifacts/systemd/). Every script is written to be invoked as `bash script.sh` so the missing executable bit ([01](01-linux-compatibility-audit.md) §5b) never matters.

---

## The matrix

| # | PowerShell script | What it does | Linux replacement | Disposition |
|---|---|---|---|---|
| 1 | `Start-Public-Server.ps1` | prereq check → build SPA → `compose up --build` → health poll → start `cloudflared` | [`scripts/deploy.sh`](artifacts/scripts/deploy.sh) + [`systemd/ci-scientists.service`](artifacts/systemd/ci-scientists.service) + `systemctl enable cloudflared` | **Replaced.** Split in three: deploy, service management, tunnel. |
| 2 | `Start-Production.ps1` | start Docker Desktop if down → `compose up -d` (no rebuild) → health → tunnel | `systemctl start ci-scientists` | **Deleted.** Docker Engine + `restart: unless-stopped` + systemd make a launcher unnecessary. |
| 3 | `Start-Team-Server.ps1` | same, exposed via Tailscale instead of Cloudflare | — | **Deleted.** Superseded by the Cloudflare model; Tailscale is not part of the target design. |
| 4 | `Start-Staging.ps1` | staging stack, offset ports, refuses unless `COMPOSE_PROJECT_NAME=pharmaci_staging` | — | **Stays on the laptop.** Still correct, still useful. |
| 5 | `Setup-AutoStart.ps1` | registers a Task Scheduler job at logon | [`systemd/ci-scientists.service`](artifacts/systemd/ci-scientists.service) | **Replaced.** `WantedBy=multi-user.target` — boots without a login session, which the Windows version could never do. |
| 6 | `Setup-Backups.ps1` | registers a daily 02:30 backup task | [`systemd/ci-backup.timer`](artifacts/systemd/ci-backup.timer) | **Replaced.** |
| 7 | `Setup-Watchdog.ps1` | registers a 5-minute health task | [`systemd/ci-watchdog.timer`](artifacts/systemd/ci-watchdog.timer) | **Replaced.** |
| 8 | `Watch-Production.ps1` | health check → one gentle `compose up -d` self-heal → email alert, de-duped via a state file | [`scripts/watchdog.sh`](artifacts/scripts/watchdog.sh) | **Replaced**, semantics preserved including de-dupe. |
| 9 | `Backup-Production.ps1` | `pg_dump` + MinIO mirror → OneDrive, retention 14d | [`scripts/backup.sh`](artifacts/scripts/backup.sh) | **Replaced.** Destination changes from OneDrive to S3-compatible object storage. |
| 10 | `Restore-Production.ps1` | restore a backup into staging (default) or prod (extra confirm) | [`scripts/restore.sh`](artifacts/scripts/restore.sh) | **Replaced**, plus the TimescaleDB pre/post-restore sequence the original lacks. |
| 11 | `Clone-ProdToStaging.ps1` | prod `pg_dump` → staging restore, optional MinIO mirror | [`scripts/clone-prod-to-local.sh`](artifacts/scripts/clone-prod-to-local.sh) | **Replaced.** Source becomes remote (SSH), and a **scrub step is added** ([07](07-laptop-as-staging.md) §4). |
| 12 | `Promote-StagingToProduction.ps1` | commit → backup prod → merge staging→main → rebuild → health | merge+push on the laptop, then `deploy.sh` on the VM | **Split.** The local-rebuild half is now wrong and misleading — gut it. |
| 13 | `Rotate-Secret.ps1` | swap a key in both `.env` files, recreate affected services | [`scripts/rotate-secret.sh`](artifacts/scripts/rotate-secret.sh) | **Replaced.** Becomes obsolete once BC-8 (SOPS) ships. |
| 14 | `Which-Env.ps1` | prints a PROD/STAGING banner | — | **Stays on the laptop**, but must be updated ([07](07-laptop-as-staging.md) §2c). |
| 15 | `Publish-ToSharedDrive.ps1` | publishes a copy to a shared OneDrive library | — | **Deleted.** This is the mechanism behind the July API-key exposure incident: a folder copy carried `DOCS/anthropic api key.txt` into a shared library. It should not exist on any machine. |

---

## Semantic differences worth knowing

These are the places where the Linux replacement is not a like-for-like translation. Each is an improvement, but each will surprise you once.

### Autostart runs without a login

Windows Task Scheduler triggered `Start-Production.ps1` **at logon**. If the box rebooted and nobody logged in, production stayed down. systemd's `multi-user.target` has no such dependency — the stack returns on boot, unattended, headless. This removes a whole failure mode rather than porting it.

### The watchdog's self-heal is gentler and rarer

`Watch-Production.ps1` ran `docker compose up -d` as a self-heal — the same reconcile that recovered a real outage. That still works, but on Linux `restart: unless-stopped` under a healthy Docker daemon already handles single-container crashes. The watchdog's remaining job is the case Docker cannot fix: the API process is up but not answering, or the tunnel died.

`watchdog.sh` therefore does three things in order — check `/health`, check `cloudflared` is active, and only then attempt one reconcile — and it **will not** attempt a reconcile while the init container is running, which the original could and which is how you turn a slow start into a restart loop.

### Backup destination and format

OneDrive does not exist on Linux, and using it via `rclone` would keep the property that made the July incident possible: backups landing in a synced, shared-by-default location. The replacement writes to S3-compatible object storage (Cloudflare R2, Backblaze B2, or a second MinIO on a backup VM) with **server-side encryption and a non-shared bucket**.

`backup.sh` keeps the original's shape — `pg_dump -Fc` plus a MinIO mirror plus retention pruning — and adds:
- a `sha256` manifest per backup set,
- a **restore-verify** flag that pipes the dump through `pg_restore --list` to prove it is readable before declaring success,
- non-zero exit on any failure so the systemd unit's `OnFailure=` actually fires.

> The bigger change this plan recommends is moving from nightly-full-`pg_dump` to **pgBackRest with WAL archiving** ([06](06-data-migration-and-cutover.md) §8), which takes RPO from 24 h to minutes. `backup.sh` is the like-for-like port; pgBackRest is the upgrade. Ship the port at cutover, the upgrade within the month.

### Restore gains a TimescaleDB step

`Restore-Production.ps1` does a plain `pg_restore`. Against a TimescaleDB database that is **subtly wrong** — hypertable chunk metadata ends up inconsistent while the restore appears to succeed. `restore.sh` wraps the restore in `timescaledb_pre_restore()` / `timescaledb_post_restore()` and verifies `timescaledb_information.chunks` afterwards. See [06](06-data-migration-and-cutover.md) §3b.

This is a **latent bug in the current Windows tooling**, not just a porting detail. If you have ever test-restored on the laptop and thought it fine, re-check the chunk count.

### Secret rotation stops being a script

`Rotate-Secret.ps1` edits two `.env` files. At 3 hosts that is tedious; at 20 it is a liability. `rotate-secret.sh` is the direct port for Stage A, but BC-8 replaces the whole approach with SOPS+age-encrypted secrets committed to git and decrypted at deploy time — one edit, one commit, every host picks it up on next deploy. See [09](09-security-hardening.md) §3.

### Health polling

`Invoke-WebRequest -TimeoutSec 3` in a retry loop becomes:

```bash
curl -fsS --max-time 5 http://localhost:8000/health
```

`-f` makes HTTP ≥400 a non-zero exit, which is what the loop actually wants. The PowerShell version relied on an exception, which is equivalent but less obvious.

---

## systemd unit design

Three units and three timers. Full files in [artifacts/systemd/](artifacts/systemd/).

| Unit | Type | Purpose |
|---|---|---|
| `ci-scientists.service` | oneshot, `RemainAfterExit=yes` | Brings the stack up at boot, ordered `After=docker.service`. **Does not run the init chain** — deliberate, per BC-7. Gives you one `systemctl restart ci-scientists` handle. |
| `ci-backup.service` + `.timer` | oneshot, daily 02:30 | Runs `backup.sh`. `OnFailure=ci-alert@%n.service`. |
| `ci-watchdog.service` + `.timer` | oneshot, every 5 min | Runs `watchdog.sh`. |
| `ci-docker-prune.service` + `.timer` | oneshot, weekly Sun 04:00 | `docker system prune -af --filter until=168h` + `docker builder prune`. The disk-fill guard. |
| `ci-alert@.service` | template | `OnFailure` handler — emails/Slacks which unit failed. One handler for all of them. |

**Why `oneshot` + `RemainAfterExit` rather than a long-running unit:** Docker Compose already owns process supervision via `restart: unless-stopped`. A systemd unit that tried to *be* the supervisor would fight it. The unit's job is ordering and a management handle, nothing more.

---

## What has no equivalent, and does not need one

| Windows thing | Why nothing replaces it |
|---|---|
| Docker Desktop | Docker Engine has no GUI and needs none. `docker compose ps` and `docker stats` cover it. |
| WSL2 / `.wslconfig` | No VM. Container limits are cgroups against real host RAM. |
| `winget` | apt. |
| Desktop shortcuts | Headless server. |
| `Get-Process cloudflared \| Stop-Process` | `systemctl stop cloudflared`. |
| Task Scheduler GUI | `systemctl list-timers` shows next/last run for every timer in one line each — strictly better. |
| OneDrive sync | Deliberately absent. See #15 above. |
| Electron/NSIS packaging | Desktop distribution, unrelated to the server. |

---

## Porting checklist

- [ ] All 6 replacement scripts copied to `/opt/ci-scientists/DOCS/vm-migration/artifacts/scripts/` and **read** before first run
- [ ] `bash -n <script>` (syntax check) passes on each
- [ ] `backup.sh` runs successfully by hand, produces a file, and the `pg_restore --list` verification passes
- [ ] `restore.sh` rehearsed into a scratch database — including the chunk-count check
- [ ] `watchdog.sh` tested by deliberately stopping the `api` container: it detects, heals, and alerts
- [ ] `deploy.sh` tested end to end, including its refuse-if-backup-failed path
- [ ] All timers enabled and visible in `systemctl list-timers 'ci-*'`
- [ ] `ci-alert@.service` proven to deliver — stop a unit and confirm the alert arrives
- [ ] `Publish-ToSharedDrive.ps1` deleted from every machine
- [ ] `Promote-StagingToProduction.ps1` gutted so it cannot claim to have deployed anything

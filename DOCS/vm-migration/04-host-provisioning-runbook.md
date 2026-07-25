# Ubuntu Host Provisioning Runbook

**Date:** 2026-07-24
**Target:** Ubuntu Server 24.04 LTS (Noble), x86-64, 8 vCPU / 32 GB / 500 GB NVMe.
**Outcome:** a running production stack behind a Cloudflare named tunnel, managed by systemd, with backups and a watchdog.
**Time:** ~90 minutes, of which ~40 is the Docker image build.

A scripted version of steps 1–7 is [artifacts/bootstrap-ubuntu.sh](artifacts/bootstrap-ubuntu.sh). Read it before running it. This document is the annotated form — run it by hand the first time so you understand what the box is.

Every command assumes you are `ci` (a non-root sudoer created in step 2), and that the repo will live at `/opt/ci-scientists`.

---

## 0. Before you start

You need:

- [ ] SSH access to a fresh Ubuntu 24.04 VM, root or a sudoer.
- [ ] The VM's public IP (or hostname) — for the initial SSH only. It will not be a public ingress.
- [ ] Your Cloudflare account with the `CI-SCIENTISTS.COM` zone. **Rotate the credentials in `Cloudflare.txt` first** — see [09](09-security-hardening.md) §1. Do not carry the current tunnel token to the VM.
- [ ] A way to get the code onto the box — see [06](06-data-migration-and-cutover.md) §2. `git ls-remote origin` currently shows **no `main` branch on the remote**, so this is not yet solved.
- [ ] The production `.env` values. **Do not copy the file from Windows** (CRLF); re-create it on the VM from [artifacts/compose/env.prod.template](artifacts/compose/env.prod.template).

---

## 1. Baseline OS

```bash
sudo apt-get update && sudo apt-get -y upgrade
sudo apt-get install -y \
  ca-certificates curl gnupg git ufw fail2ban unattended-upgrades \
  htop ncdu jq rsync postgresql-client-16 age

sudo timedatectl set-timezone UTC        # the stack assumes UTC everywhere (FreshRSS TZ: UTC)
```

**Why UTC:** `docker-compose.yml:373` sets `TZ: UTC` for FreshRSS, celery beat crontabs are UTC, and the live-events embargo logic converts to UTC. A host in local time will produce off-by-hours scheduling that is miserable to debug.

Enable unattended security updates, but **not** automatic reboots — a reboot mid-crawl is survivable, a reboot mid-Postgres-checkpoint at 3 a.m. unattended is a bad habit:

```bash
sudo dpkg-reconfigure -plow unattended-upgrades   # answer Yes
echo 'Unattended-Upgrade::Automatic-Reboot "false";' | sudo tee /etc/apt/apt.conf.d/51-no-auto-reboot
```

## 2. User and SSH hardening

```bash
sudo adduser --disabled-password --gecos "" ci
sudo usermod -aG sudo ci
sudo mkdir -p /home/ci/.ssh && sudo chmod 700 /home/ci/.ssh
# paste your public key:
sudo tee /home/ci/.ssh/authorized_keys < ~/.ssh/id_ed25519.pub >/dev/null
sudo chown -R ci:ci /home/ci/.ssh && sudo chmod 600 /home/ci/.ssh/authorized_keys
```

Then disable password and root SSH:

```bash
sudo tee /etc/ssh/sshd_config.d/99-hardening.conf >/dev/null <<'EOF'
PermitRootLogin no
PasswordAuthentication no
KbdInteractiveAuthentication no
MaxAuthTries 3
AllowUsers ci
EOF
sudo systemctl restart ssh
```

> **Test the new login in a second terminal before closing this one.** Locking yourself out of a box you just built is a bad start.

## 3. Firewall

The design intent is that **the VM has no public ingress at all** except SSH. Cloudflare reaches the app through an outbound tunnel; nothing needs to be open inbound.

```bash
sudo ufw default deny incoming
sudo ufw default allow outgoing
sudo ufw limit 22/tcp comment 'ssh (rate-limited)'
sudo ufw --force enable
sudo ufw status verbose
```

**Do not open 8000, 5432, 6379, 9000, 9001, 5555, or 8081.** The compose file already binds every one of them to `127.0.0.1`, and `cloudflared` connects to `localhost:8000` from *inside* the box. If you ever find yourself opening 8000 to "test it," use `ssh -L 8000:localhost:8000 ci@<vm>` instead.

Better still, once the tunnel works: put SSH behind Cloudflare Access too and close 22. See [05](05-cloudflare-and-networking.md) §6.

## 4. Docker Engine (not Docker Desktop)

```bash
sudo install -m 0755 -d /etc/apt/keyrings
curl -fsSL https://download.docker.com/linux/ubuntu/gpg \
  | sudo gpg --dearmor -o /etc/apt/keyrings/docker.gpg
sudo chmod a+r /etc/apt/keyrings/docker.gpg
echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.gpg] \
https://download.docker.com/linux/ubuntu $(. /etc/os-release && echo $VERSION_CODENAME) stable" \
  | sudo tee /etc/apt/sources.list.d/docker.list >/dev/null

sudo apt-get update
sudo apt-get install -y docker-ce docker-ce-cli containerd.io \
                        docker-buildx-plugin docker-compose-plugin

sudo usermod -aG docker ci
newgrp docker      # or log out and back in
docker compose version
```

**No Docker Desktop, no WSL2.** This is the layer whose absence removes the entire class of incidents this project has hit — the vanished registry key, the missing `docker.exe`, the 42 GB private-commit leak, the vhdx attach block. There is no VM here; containers are host processes in namespaces.

### 4a. Daemon configuration — the disk-fill guard

This project has had **three** disk-fill outages. Configure the guard before the first build, not after the first incident:

```bash
sudo tee /etc/docker/daemon.json >/dev/null <<'EOF'
{
  "log-driver": "json-file",
  "log-opts": { "max-size": "50m", "max-file": "3" },
  "builder": { "gc": { "enabled": true, "defaultKeepStorage": "20GB" } },
  "live-restore": true
}
EOF
sudo systemctl restart docker
```

- **`log-opts`** caps container logs. Without it, a chatty `celery_worker` fills the disk. This is the direct fix for the log half of the 2026-07-14 outage.
- **`builder.gc.defaultKeepStorage`** caps the build cache. The 2026-07-14 outage was 20 GB of build cache plus 20 GB of scanner scratch.
- **`live-restore`** keeps containers running across a Docker daemon restart. Genuinely valuable on a production box.

Add a weekly prune as a belt-and-braces measure ([artifacts/systemd/ci-docker-prune.timer](artifacts/systemd/ci-docker-prune.timer)).

## 5. Filesystem layout

```bash
sudo mkdir -p /opt/ci-scientists /var/backups/ci /var/log/ci
sudo chown -R ci:ci /opt/ci-scientists /var/backups/ci /var/log/ci
```

If you provisioned a separate data disk (recommended — it makes resizing and snapshotting independent of the OS disk), mount it at `/var/lib/docker` **before** installing Docker, or move Docker's root afterwards. Named volumes (`postgres_data`, `minio_data`, `live_media`, …) all live under `/var/lib/docker/volumes`, so that is the directory whose growth matters.

```bash
# Example, if /dev/sdb is the data disk:
sudo mkfs.ext4 -L cidata /dev/sdb
echo 'LABEL=cidata /var/lib/docker ext4 defaults,noatime 0 2' | sudo tee -a /etc/fstab
sudo systemctl stop docker && sudo mount -a && sudo systemctl start docker
```

## 6. Get the code onto the box

**Preferred — git clone** (this is also what fixes the CRLF hazard in [01](01-linux-compatibility-audit.md) §5a, because Linux git checks out LF):

```bash
cd /opt
git clone https://github.com/dikshantbhatia09/pharmapulse-ci-platform.git ci-scientists
cd ci-scientists && git checkout main
```

⚠️ **This does not work today.** `git ls-remote --heads origin` returns exactly one ref — `refs/heads/backup/stash-2026-07-13`. There is no `main` on the remote. Push it first, or use the bundle path in [06](06-data-migration-and-cutover.md) §2.

**Verify the case-sensitive mount targets exist** — on Linux a missing bind-mount source is silently created as an empty directory, and alert generation then renders with no templates:

```bash
cd /opt/ci-scientists
ls -d TEMPLATES skills DOCS/files || echo "MISSING — do not proceed"
```

## 7. Configure the environment

**Do not copy `pharma_ci/.env` from the Windows box.** It has CRLF line endings, and `docker compose --env-file` will happily read `AUTH_SECRET_KEY=abc\r`, giving you a secret with a trailing carriage return that fails in ways you will not enjoy diagnosing.

```bash
cd /opt/ci-scientists/pharma_ci
cp ../DOCS/vm-migration/artifacts/compose/env.prod.template .env
chmod 600 .env
nano .env         # fill in every REPLACE_ME
```

Values that **must** carry over unchanged from the old box, or you lose data access:

| Variable | Why it must not change |
|---|---|
| `ENCRYPTION_KEY` | Fernet key encrypting provider API keys/tokens stored in `ai_model_configs` / `transcription_configs`. A new key makes every saved key undecryptable. |
| `POSTGRES_DB` / `POSTGRES_USER` / `POSTGRES_PASSWORD` | Must match what the restored dump expects. |
| `S3_ACCESS_KEY` / `S3_SECRET_KEY` | These are MinIO's root credentials (`docker-compose.yml:48-49`). Changing them orphans the restored object store. |

Values that **should** change:

| Variable | New value |
|---|---|
| `AUTH_SECRET_KEY` | Rotate. Signs out all sessions once — acceptable at cutover, and it should not have lived on a laptop. |
| `ADMIN_PASSWORD` | Rotate. |
| `CLOUDFLARE_TUNNEL_TOKEN` | New named tunnel for the VM. The old one stays on the laptop until cutover, then is deleted. |
| `WEB_ORIGINS` | `https://app.ci-scientists.com` — lock CORS now that the hostname is stable. |
| All LLM provider keys | Rotate as part of [09](09-security-hardening.md) §1. |
| `COMPOSE_PROJECT_NAME` | `pharma_ci` (keep — it pins the volume names). |

Verify no CRLF crept in:

```bash
file .env | grep -q CRLF && echo "CRLF PRESENT — fix with: sed -i 's/\r$//' .env"
```

## 8. Build the SPA and the images

If you took the recommended path of baking `dist/` into the image ([artifacts/compose/Dockerfile.web-baked](artifacts/compose/Dockerfile.web-baked)), skip the Node install — the build happens inside Docker.

Otherwise, install Node 22 and build on the host:

```bash
curl -fsSL https://deb.nodesource.com/setup_22.x | sudo -E bash -
sudo apt-get install -y nodejs
cd /opt/ci-scientists && npm ci && npm run build     # produces ./dist
```

> Pin **Node 22**, matching the Dockerfile's `node:22-slim`. The laptop currently runs Node 26; a version skew between where `dist/` is built and where it is served is a real source of "works on my machine."

Then build the images:

```bash
cd /opt/ci-scientists/pharma_ci
docker compose build          # ~30-40 min cold: ~1 GB browser layer + torch + LibreOffice
```

## 9. First bring-up — and the init-chain trap

**Read this before typing `docker compose up`.**

The `init` service runs `alembic upgrade head` plus **112 `python scripts/*.py`** invocations and takes ~10 minutes (`docker-compose.yml:54-169`). `api`, `celery_worker`, both live workers, and `celery_beat` all declare `depends_on: init: condition: service_completed_successfully`. A plain `docker compose up` therefore blocks for ten minutes and — as this project has already experienced in production — can leave the app tier in `Created` state, which is an outage.

**Run init explicitly, then start services:**

```bash
cd /opt/ci-scientists/pharma_ci

# 1. Infrastructure first
docker compose up -d postgres redis minio ollama
docker compose ps          # wait for postgres healthy

# 2. Schema + seed, in the foreground, where you can watch it
docker compose run --rm init

# 3. Then the app tier — raw `start`, not `up`, so nothing re-evaluates depends_on
docker compose up -d --no-deps api celery_worker celery_beat flower freshrss \
                                live_worker_interim live_worker_final ollama-pull
```

This is what [artifacts/scripts/deploy.sh](artifacts/scripts/deploy.sh) does. The permanent fix is BC-7 in [02](02-target-topology.md) — split `init` into a deploy-time migration step and drop the `depends_on` gate.

Health check:

```bash
curl -fsS http://localhost:8000/health && echo OK
docker compose ps
```

## 10. Cloudflare tunnel

Full walkthrough with DNS, Access, and WAF: **[05-cloudflare-and-networking.md](05-cloudflare-and-networking.md)**. The short version:

```bash
# Cloudflare apt repo
curl -fsSL https://pkg.cloudflare.com/cloudflare-main.gpg \
  | sudo tee /usr/share/keyrings/cloudflare-main.gpg >/dev/null
echo "deb [signed-by=/usr/share/keyrings/cloudflare-main.gpg] \
https://pkg.cloudflare.com/cloudflared any main" \
  | sudo tee /etc/apt/sources.list.d/cloudflared.list
sudo apt-get update && sudo apt-get install -y cloudflared

# Install the named tunnel as a systemd service
sudo cloudflared service install <YOUR_NEW_TUNNEL_TOKEN>
sudo systemctl enable --now cloudflared
systemctl status cloudflared --no-pager
```

`cloudflared service install` writes a systemd unit on Linux exactly as it writes a Windows service on Windows — this is the *same command*, and it is the piece of the Windows setup that ports with zero effort.

## 11. systemd — autostart, backup, watchdog

These replace `Setup-AutoStart.ps1`, `Setup-Backups.ps1`, and `Setup-Watchdog.ps1`. See [08](08-powershell-to-linux-port-matrix.md) for the semantic mapping.

```bash
sudo cp /opt/ci-scientists/DOCS/vm-migration/artifacts/systemd/*.service /etc/systemd/system/
sudo cp /opt/ci-scientists/DOCS/vm-migration/artifacts/systemd/*.timer   /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now ci-scientists.service
sudo systemctl enable --now ci-backup.timer ci-watchdog.timer ci-docker-prune.timer
systemctl list-timers 'ci-*' --no-pager
```

**Autostart note:** with `restart: unless-stopped` on every service and Docker enabled at boot, containers already return after a reboot without any unit at all. `ci-scientists.service` exists to make the intent explicit, to order correctly against `docker.service` and `cloudflared.service`, and to give you one `systemctl restart ci-scientists` handle. It does **not** run the init chain — deliberately, per step 9.

## 12. Verify

```bash
bash /opt/ci-scientists/DOCS/vm-migration/artifacts/scripts/health.sh
```

Manual checklist:

- [ ] `curl -fsS localhost:8000/health` → 200
- [ ] `https://app.ci-scientists.com` loads the SPA and the login page
- [ ] Admin login works
- [ ] `docker compose ps` — all services `Up`, none restarting
- [ ] `docker compose logs --since 10m celery_worker | grep -i error` — clean
- [ ] Flower at `localhost:5555` (via SSH tunnel) shows workers registered on `crawl`, `crawl_low`, `filter`, `enrich`, `dispatch`, `ctgov`
- [ ] `docker compose logs celery_beat --since 10m` shows the schedule loaded
- [ ] `ufw status` — only 22 open
- [ ] `sudo systemctl is-enabled docker cloudflared ci-scientists` → all `enabled`
- [ ] Reboot the VM. Everything comes back with no operator action. **Actually do this**, now, while nothing depends on the box.

## 13. Post-provision: FreshRSS one-time setup

FreshRSS ships with no account and its own internal poll cron (`CRON_MIN: "3,33"`). Until it is configured, feed fetch is a harmless no-op — the same first-run step documented for staging in [../ENVIRONMENTS.md](../ENVIRONMENTS.md).

1. `ssh -L 8081:localhost:8081 ci@<vm>` and open `http://localhost:8081`.
2. Complete the install wizard, create a user.
3. Profile → API → generate an API password.
4. Put it in `pharma_ci/.env` as `FRESHRSS_API_USER` / `FRESHRSS_API_PASSWORD`.
5. `docker compose restart celery_worker celery_beat`
6. Subscriptions → Import → `pharma_ci/config/publisher_feeds.opml`.

If you are restoring the laptop's FreshRSS volumes instead ([06](06-data-migration-and-cutover.md) §4), skip this — the accounts and subscriptions come with the volume.

---

## Sanity notes

- **Never run `docker compose down -v` in `/opt/ci-scientists`.** `-v` deletes the named volumes — that is the database. The rule from [../ENVIRONMENTS.md](../ENVIRONMENTS.md) transfers unchanged, and on a server there is no "are you sure" dialog to save you.
- **`COMPOSE_PROJECT_NAME=pharma_ci` is load-bearing.** It pins volume names to `pharma_ci_postgres_data` etc. Rename the directory and the volumes still resolve; change this variable and the stack silently comes up against empty volumes.
- **Editing `.env` or the compose file changes nothing** until an explicit `docker compose up -d`. That is a feature — it means you can stage a config change and apply it at a chosen moment.
- **Take a backup before every rebuild.** [artifacts/scripts/deploy.sh](artifacts/scripts/deploy.sh) does this automatically and refuses to proceed if the backup fails.

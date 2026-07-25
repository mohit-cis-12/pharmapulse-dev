#!/usr/bin/env bash
# bootstrap-ubuntu.sh — provision a bare Ubuntu 24.04 LTS host for CI Scientists.
#
# Covers steps 1-5 of DOCS/vm-migration/04-host-provisioning-runbook.md:
#   OS baseline, ci user, SSH hardening, ufw, Docker Engine, filesystem layout.
#
# It deliberately does NOT: clone the repo, write .env, build images, start the
# stack, or install cloudflared. Those need decisions and secrets, so they stay
# manual — see 04 §6 onward.
#
# Run as root (or via sudo) on a fresh VM:
#     bash bootstrap-ubuntu.sh /path/to/your_ed25519.pub
#
# Idempotent: safe to re-run.

set -euo pipefail

PUBKEY_FILE="${1:-}"
CI_USER="ci"
APP_ROOT="/opt/ci-scientists"

log()  { printf '\n\033[1;36m==> %s\033[0m\n' "$*"; }
warn() { printf '\033[1;33m[warn] %s\033[0m\n' "$*"; }
die()  { printf '\033[1;31m[fail] %s\033[0m\n' "$*" >&2; exit 1; }

[[ $EUID -eq 0 ]] || die "run as root:  sudo bash $0 <pubkey>"
[[ -n "$PUBKEY_FILE" && -f "$PUBKEY_FILE" ]] \
  || die "usage: sudo bash $0 /path/to/id_ed25519.pub   (an SSH public key is required — this script disables password login)"

grep -q 'VERSION_ID="24.04"' /etc/os-release \
  || warn "not Ubuntu 24.04 — continuing, but the plan is written against 24.04 LTS"

# ── 1. OS baseline ───────────────────────────────────────────────────────────
log "OS baseline"
export DEBIAN_FRONTEND=noninteractive
apt-get update
apt-get -y upgrade
apt-get install -y --no-install-recommends \
  ca-certificates curl gnupg git ufw fail2ban unattended-upgrades \
  htop ncdu jq rsync postgresql-client-16 age tar gzip

# The whole stack assumes UTC: FreshRSS TZ, celery beat crontabs, live-events
# embargo conversion. A host in local time produces off-by-hours scheduling.
timedatectl set-timezone UTC

# Security updates, but never an unattended reboot on a production DB host.
echo 'Unattended-Upgrade::Automatic-Reboot "false";' > /etc/apt/apt.conf.d/51-no-auto-reboot
systemctl enable --now unattended-upgrades

# Cap the journal so logs can never be the thing that fills the disk.
sed -i 's/^#\?SystemMaxUse=.*/SystemMaxUse=1G/' /etc/systemd/journald.conf
systemctl restart systemd-journald

# ── 2. Service user ──────────────────────────────────────────────────────────
log "user: $CI_USER"
if ! id -u "$CI_USER" >/dev/null 2>&1; then
  adduser --disabled-password --gecos "" "$CI_USER"
fi
usermod -aG sudo "$CI_USER"

install -d -m 700 -o "$CI_USER" -g "$CI_USER" "/home/$CI_USER/.ssh"
install -m 600 -o "$CI_USER" -g "$CI_USER" "$PUBKEY_FILE" "/home/$CI_USER/.ssh/authorized_keys"

# ── 3. SSH hardening ─────────────────────────────────────────────────────────
log "SSH hardening"
cat > /etc/ssh/sshd_config.d/99-ci-hardening.conf <<EOF
PermitRootLogin no
PasswordAuthentication no
KbdInteractiveAuthentication no
MaxAuthTries 3
AllowUsers $CI_USER
EOF
sshd -t || die "sshd config invalid — NOT restarting ssh"
systemctl restart ssh
warn "TEST 'ssh $CI_USER@<host>' IN A SECOND TERMINAL BEFORE CLOSING THIS ONE."

systemctl enable --now fail2ban

# ── 4. Firewall ──────────────────────────────────────────────────────────────
# Design intent: NO public inbound except SSH. Cloudflare reaches the app over
# an outbound tunnel; every service port is 127.0.0.1-bound in compose.
log "firewall (default-deny inbound, ssh only)"
ufw --force reset >/dev/null
ufw default deny incoming
ufw default allow outgoing
ufw limit 22/tcp comment 'ssh (rate-limited)'
ufw --force enable
ufw status verbose

# ── 5. Docker Engine (NOT Docker Desktop) ────────────────────────────────────
log "Docker Engine"
install -m 0755 -d /etc/apt/keyrings
if [[ ! -f /etc/apt/keyrings/docker.gpg ]]; then
  curl -fsSL https://download.docker.com/linux/ubuntu/gpg \
    | gpg --dearmor -o /etc/apt/keyrings/docker.gpg
  chmod a+r /etc/apt/keyrings/docker.gpg
fi
cat > /etc/apt/sources.list.d/docker.list <<EOF
deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.gpg] https://download.docker.com/linux/ubuntu $(. /etc/os-release && echo "$VERSION_CODENAME") stable
EOF
apt-get update
apt-get install -y docker-ce docker-ce-cli containerd.io \
                   docker-buildx-plugin docker-compose-plugin
usermod -aG docker "$CI_USER"

# The disk-fill guard. This project has had THREE disk-fill outages:
# scanner temp files, a 20GB builder GC policy, and WSL crash dumps.
log "docker daemon config (log caps + builder GC)"
cat > /etc/docker/daemon.json <<'EOF'
{
  "log-driver": "json-file",
  "log-opts": { "max-size": "50m", "max-file": "3" },
  "builder": { "gc": { "enabled": true, "defaultKeepStorage": "20GB" } },
  "live-restore": true
}
EOF
systemctl enable docker
systemctl restart docker
docker compose version

# ── 6. Filesystem layout ─────────────────────────────────────────────────────
log "directories"
install -d -o "$CI_USER" -g "$CI_USER" "$APP_ROOT" /var/backups/ci /var/log/ci /etc/ci
chmod 750 /etc/ci

# ── 7. Report ────────────────────────────────────────────────────────────────
log "done"
cat <<EOF

Provisioned:
  user            $CI_USER (sudo, key-only SSH)
  firewall        default-deny inbound, 22/tcp only
  docker          $(docker --version | cut -d, -f1)
  compose         $(docker compose version --short 2>/dev/null || echo '?')
  timezone        $(timedatectl show -p Timezone --value)
  app root        $APP_ROOT
  backups         /var/backups/ci
  logs            /var/log/ci

Disk:
$(df -h / /var/lib/docker 2>/dev/null | sed 's/^/  /')

Memory:
$(free -h | sed 's/^/  /')

NEXT (04-host-provisioning-runbook.md §6 onward), as $CI_USER:
  1. git clone the repo into $APP_ROOT   -- NOT rsync (CRLF + exec bits)
  2. verify:  ls -d TEMPLATES skills DOCS/files     <- case-sensitive on Linux
  3. create pharma_ci/.env from artifacts/compose/env.prod.template  (chmod 600)
  4. docker compose build                            (~30-40 min)
  5. docker compose up -d postgres redis minio ollama
     docker compose run --rm init                    (~10 min -- do NOT 'compose up')
     docker compose up -d --no-deps api celery_worker celery_beat flower freshrss \\
                                     live_worker_interim live_worker_final
  6. install cloudflared + the named tunnel          (05-cloudflare-and-networking.md)
  7. install the systemd units                       (artifacts/systemd/)
  8. REBOOT and confirm everything returns unattended.

EOF

#!/usr/bin/env bash
# rotate-secret.sh — replace one value in .env and recreate the services that
# read it.
#
# Replaces Rotate-Secret.ps1.
#
#   bash rotate-secret.sh OPENAI_API_KEY              # prompts (hidden input)
#   bash rotate-secret.sh OPENAI_API_KEY sk-...       # non-interactive
#   bash rotate-secret.sh AUTH_SECRET_KEY --generate  # generate a strong value
#   bash rotate-secret.sh OPENAI_API_KEY --no-restart # edit only
#
# THIS IS A STAGE-A TOOL. At three or more hosts it does not scale and has no
# rotation story — BC-8 replaces the whole approach with SOPS+age encrypted
# secrets in git, decrypted at deploy time. See 09-security-hardening.md §3.

set -euo pipefail

APP_ROOT="${APP_ROOT:-/opt/ci-scientists}"
COMPOSE_DIR="$APP_ROOT/pharma_ci"
ENV_FILE="$COMPOSE_DIR/.env"

KEY="${1:-}"; VALUE="${2:-}"
RESTART=1; GENERATE=0
for a in "$@"; do case "$a" in
  --no-restart) RESTART=0; [[ "$VALUE" == "--no-restart" ]] && VALUE="" ;;
  --generate)   GENERATE=1; [[ "$VALUE" == "--generate"   ]] && VALUE="" ;;
esac; done

die() { printf '\033[1;31m[fail] %s\033[0m\n' "$*" >&2; exit 1; }
log() { printf '\n\033[1;36m==> %s\033[0m\n' "$*"; }

[[ -n "$KEY" ]] || die "usage: bash rotate-secret.sh <KEY> [value|--generate] [--no-restart]"
[[ -f "$ENV_FILE" ]] || die "no .env at $ENV_FILE"

# ── Guard the one key that must not be casually rotated ──────────────────────
if [[ "$KEY" == "ENCRYPTION_KEY" ]]; then
  cat >&2 <<'EOF'

  REFUSING to rotate ENCRYPTION_KEY.

  It Fernet-encrypts provider API keys and tokens stored in ai_model_configs
  and transcription_configs (app/crypto.py). Rotating it WITHOUT re-encrypting
  every affected row makes them permanently undecryptable, and it fails LATE —
  at the first LLM call, far from the cause.

  There is no re-encryption migration in this repo. Write one first.

EOF
  exit 1
fi

if [[ $GENERATE -eq 1 ]]; then
  VALUE="$(head -c 48 /dev/urandom | base64 | tr -d '+/=' | head -c 64)"
  echo "  generated a 64-char value"
elif [[ -z "$VALUE" ]]; then
  read -r -s -p "  new value for $KEY: " VALUE; echo
fi
[[ -n "$VALUE" ]] || die "empty value"

# ── Back up the .env before touching it ──────────────────────────────────────
BAK="$ENV_FILE.bak.$(date -u +%Y%m%dT%H%M%SZ)"
cp -p "$ENV_FILE" "$BAK"; chmod 600 "$BAK"
echo "  backup: $BAK"

# ── Rewrite. python, not sed: the value may contain / & \ and other sed metachars. ──
log "updating $KEY"
KEY="$KEY" VALUE="$VALUE" ENV_FILE="$ENV_FILE" python3 - <<'PY'
import os
key, value, path = os.environ["KEY"], os.environ["VALUE"], os.environ["ENV_FILE"]
lines = open(path, encoding="utf-8").read().splitlines()
found = False
for i, ln in enumerate(lines):
    if ln.startswith(f"{key}="):
        lines[i] = f"{key}={value}"
        found = True
if not found:
    lines.append(f"{key}={value}")
open(path, "w", encoding="utf-8", newline="\n").write("\n".join(lines) + "\n")
print(f"  {'replaced' if found else 'appended'} {key}")
PY
chmod 600 "$ENV_FILE"

# CRLF would give you a secret with a trailing carriage return.
grep -q $'\r' "$ENV_FILE" && { sed -i 's/\r$//' "$ENV_FILE"; echo "  stripped CRLF"; }

# ── Recreate the services that read it ───────────────────────────────────────
if [[ $RESTART -eq 1 ]]; then
  cd "$COMPOSE_DIR"
  case "$KEY" in
    AUTH_SECRET_KEY|ADMIN_*|WEB_ORIGINS|STATIC_DIR)
      SVCS="api" ;;
    CLOUDFLARE_TUNNEL_TOKEN)
      log "restarting cloudflared"; sudo systemctl restart cloudflared; SVCS="" ;;
    POSTGRES_*|DATABASE_URL|REDIS_URL|CELERY_*)
      SVCS="api celery_worker celery_beat live_worker_interim live_worker_final flower" ;;
    *)
      # LLM keys, S3, FreshRSS, SMTP — read by both the API and the workers.
      SVCS="api celery_worker celery_beat live_worker_interim live_worker_final" ;;
  esac
  if [[ -n "$SVCS" ]]; then
    log "recreating: $SVCS"
    # Env changes need a RECREATE, not a restart — a restart reuses the old env.
    docker compose up -d --no-deps --force-recreate $SVCS
    printf '  waiting for api'
    for _ in $(seq 1 40); do
      curl -fsS --max-time 5 http://localhost:8000/health >/dev/null 2>&1 && { printf ' ok\n'; break; }
      printf '.'; sleep 3
    done
  fi
  [[ "$KEY" == "AUTH_SECRET_KEY" ]] && echo "  NOTE: every user session is now invalid — everyone must log in again."
else
  echo "  --no-restart: containers still hold the OLD value until recreated."
fi

log "rotated $KEY"
echo "  Remember to revoke the OLD credential at the provider — rotating here"
echo "  does not disable the old key."

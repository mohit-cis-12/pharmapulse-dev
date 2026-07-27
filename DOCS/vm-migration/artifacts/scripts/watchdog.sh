#!/usr/bin/env bash
# watchdog.sh — one health check, one gentle self-heal, one de-duped alert.
#
# Replaces Watch-Production.ps1. Runs every 5 min via ci-watchdog.timer.
#
# Differences from the PowerShell original, all deliberate:
#   * checks the TUNNEL too — the app can be perfectly healthy and still
#     unreachable if cloudflared died.
#   * checks DISK — this platform's most frequent outage class (three incidents).
#   * WILL NOT self-heal while the init container is running. The original could,
#     which turns a slow ~10-minute start into a restart loop.
#   * checks INGESTION FRESHNESS. Every historical ingestion outage returned
#     HTTP 200 from /health throughout. A liveness-only monitor reports green
#     while nothing is being ingested.

set -uo pipefail   # NOT -e: a failing check must be handled, not abort the script

# Config FIRST (see deploy.sh). STATE must be per-environment or a staging
# watchdog run would overwrite production's alert-dedup state and suppress a
# real production alert.
CI_ENV="${CI_ENV:-prod}"
for f in "/etc/ci/${CI_ENV}.conf" /etc/ci/ci.conf; do
  if [[ -f "$f" ]]; then . "$f"; break; fi
done

: "${APP_ROOT:=/opt/ci-scientists}"
: "${HEALTH_URL:=http://localhost:8000/health}"
: "${STATE:=/var/lib/ci-watchdog-${CI_ENV}.state}"
: "${DISK_WARN_PCT:=85}"
: "${FRESHNESS_HOURS:=24}"
: "${ALERT_EMAIL:=}"
: "${SLACK_WEBHOOK:=}"
COMPOSE_DIR="${COMPOSE_DIR:-$APP_ROOT/pharma_ci}"

HOST="$(hostname)"
NOW="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
PROBLEMS=()

note() { PROBLEMS+=("$1"); }

alert() {
  local subject="$1" body="$2"
  [[ -n "$ALERT_EMAIL" ]] && command -v mail >/dev/null 2>&1 \
    && printf '%s\n' "$body" | mail -s "$subject" "$ALERT_EMAIL"
  [[ -n "$SLACK_WEBHOOK" ]] \
    && curl -fsS -X POST -H 'Content-Type: application/json' \
         --data "$(jq -Rn --arg t "$subject" --arg b "$body" '{text:($t+"\n```"+$b+"```")}')" \
         "$SLACK_WEBHOOK" >/dev/null 2>&1
  logger -t ci-watchdog "$subject"
  return 0
}

cd "$COMPOSE_DIR" 2>/dev/null || { alert "[CI] watchdog broken on $HOST" "no compose dir at $COMPOSE_DIR"; exit 1; }

# ── 1. API ───────────────────────────────────────────────────────────────────
API_OK=0
curl -fsS --max-time 5 "$HEALTH_URL" >/dev/null 2>&1 && API_OK=1
[[ $API_OK -eq 1 ]] || note "API not responding at $HEALTH_URL"

# ── 2. Tunnel ────────────────────────────────────────────────────────────────
if systemctl list-unit-files cloudflared.service >/dev/null 2>&1; then
  systemctl is-active --quiet cloudflared || note "cloudflared is not active (app unreachable from the internet)"
fi

# ── 3. Disk ──────────────────────────────────────────────────────────────────
for mnt in / /var/lib/docker; do
  [[ -d "$mnt" ]] || continue
  pct=$(df -P "$mnt" | awk 'NR==2{gsub("%","",$5); print $5}')
  [[ "${pct:-0}" -ge "$DISK_WARN_PCT" ]] && note "disk $mnt at ${pct}% (threshold ${DISK_WARN_PCT}%)"
done

# ── 4. Restarting containers ─────────────────────────────────────────────────
RESTARTING=$(docker compose ps --format '{{.Service}} {{.State}}' 2>/dev/null | grep -i restarting | awk '{print $1}' | tr '\n' ' ')
[[ -n "$RESTARTING" ]] && note "containers restarting: $RESTARTING"

# ── 5. Ingestion freshness — the check that catches the SILENT failures ──────
if [[ $API_OK -eq 1 ]]; then
  FRESH=$(docker compose exec -T postgres psql -U "${POSTGRES_USER:-postgres}" \
            -d "${POSTGRES_DB:-pharma_ci}" -At -c \
            "select count(*) from articles where created_at > now() - interval '${FRESHNESS_HOURS} hours';" 2>/dev/null)
  if [[ -n "${FRESH:-}" && "$FRESH" == "0" ]]; then
    note "NO articles ingested in ${FRESHNESS_HOURS}h — stack is up but not working"
  fi
fi

# ── 6. Self-heal — at most one attempt, and never during init ────────────────
HEALED=0
if [[ ${#PROBLEMS[@]} -gt 0 && $API_OK -eq 0 ]]; then
  if docker compose ps --format '{{.Service}} {{.State}}' 2>/dev/null | grep -qE '^init +running'; then
    note "init chain is still running (~10 min) — NOT attempting a self-heal"
  else
    logger -t ci-watchdog "attempting self-heal: docker compose up -d --no-deps"
    docker compose up -d --no-deps api celery_worker celery_beat flower \
                                   live_worker_interim live_worker_final >/dev/null 2>&1
    sleep 20
    if curl -fsS --max-time 5 "$HEALTH_URL" >/dev/null 2>&1; then
      HEALED=1; API_OK=1
      PROBLEMS=("${PROBLEMS[@]/API not responding at $HEALTH_URL/API was down; self-heal SUCCEEDED}")
    fi
  fi
fi
systemctl list-unit-files cloudflared.service >/dev/null 2>&1 \
  && ! systemctl is-active --quiet cloudflared \
  && { systemctl restart cloudflared >/dev/null 2>&1; sleep 5; }

# ── 7. De-duped notification ─────────────────────────────────────────────────
PREV="$(cat "$STATE" 2>/dev/null || echo ok)"
if [[ ${#PROBLEMS[@]} -gt 0 ]]; then
  CUR="problem"
  BODY="host: $HOST
time: $NOW
self-heal: $([[ $HEALED -eq 1 ]] && echo 'attempted, SUCCEEDED' || echo 'not attempted / did not resolve')

problems:
$(printf '  - %s\n' "${PROBLEMS[@]}")

$(docker compose ps 2>/dev/null | head -20)

$(df -h / /var/lib/docker 2>/dev/null)

$(free -h)"
  # Alert on the transition into a problem state, and re-alert daily while it
  # persists so a long-running problem is not silently forgotten.
  if [[ "$PREV" != "problem" ]] || [[ $(( $(date +%s) - $(stat -c %Y "$STATE" 2>/dev/null || echo 0) )) -gt 86400 ]]; then
    alert "[CI] PROBLEM on $HOST" "$BODY"
    touch "$STATE"
  fi
  echo "problem" > "$STATE"
  printf '%s\n' "${PROBLEMS[@]}" >&2
  exit 1
else
  [[ "$PREV" == "problem" ]] && alert "[CI] RECOVERED on $HOST" "host: $HOST
time: $NOW
all checks passing."
  echo "ok" > "$STATE"
  exit 0
fi

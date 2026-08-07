#!/usr/bin/env bash
# health.sh — full verification sweep. Read-only, safe to run any time.
#
# Use after a deploy, after a restore, and as the first thing you run when
# someone says "it's broken." Prints a PASS/FAIL line per check and exits
# non-zero if anything failed.

set -uo pipefail

# Config FIRST, then `: "${VAR:=...}"` defaults — otherwise COMPOSE_DIR is
# computed from the wrong APP_ROOT and the conf silently overrides explicit
# command-line vars. See the long note in deploy.sh; both stacks share this host.
CI_ENV="${CI_ENV:-prod}"
for f in "/etc/ci/${CI_ENV}.conf" /etc/ci/ci.conf; do
  if [[ -f "$f" ]]; then . "$f"; break; fi
done

: "${APP_ROOT:=/opt/ci-scientists}"
: "${HEALTH_URL:=http://localhost:8000/health}"
: "${PUBLIC_URL:=}"
: "${BACKUP_DIR:=/var/backups/ci}"
: "${MIN_SERVICES:=9}"
COMPOSE_DIR="${COMPOSE_DIR:-$APP_ROOT/pharma_ci}"

FAILED=0
pass() { printf '  \033[1;32mPASS\033[0m  %s\n' "$*"; }
fail() { printf '  \033[1;31mFAIL\033[0m  %s\n' "$*"; FAILED=1; }
warn() { printf '  \033[1;33mWARN\033[0m  %s\n' "$*"; }
sect() { printf '\n\033[1;36m== %s\033[0m\n' "$*"; }

cd "$COMPOSE_DIR" 2>/dev/null || { echo "no compose dir at $COMPOSE_DIR"; exit 1; }
. ./.env 2>/dev/null || true
PGUSER="${POSTGRES_USER:-postgres}"; PGDB="${POSTGRES_DB:-pharma_ci}"

sect "Containers"
docker compose ps --format '{{.Service}}\t{{.State}}\t{{.Status}}' | sed 's/^/  /'
UP=$(docker compose ps --format '{{.State}}' | grep -ci running)
RESTARTING=$(docker compose ps --format '{{.State}}' | grep -ci restarting)
[[ "$UP" -ge "$MIN_SERVICES" ]] && pass "$UP services running" || fail "only $UP services running (expect >=$MIN_SERVICES)"
[[ "$RESTARTING" -eq 0 ]] && pass "none restarting" || fail "$RESTARTING restarting"

sect "API"
if curl -fsS --max-time 5 "$HEALTH_URL" >/dev/null 2>&1; then
  MS=$(curl -o /dev/null -s -w '%{time_total}' "$HEALTH_URL")
  pass "GET /health 200 (${MS}s)"
else
  fail "GET /health did not return 200"
fi
if [[ -n "$PUBLIC_URL" ]]; then
  CODE=$(curl -s -o /dev/null -w '%{http_code}' --max-time 10 "$PUBLIC_URL" || echo 000)
  [[ "$CODE" =~ ^(200|302|401)$ ]] && pass "public $PUBLIC_URL -> $CODE" || fail "public $PUBLIC_URL -> $CODE"
fi

sect "Database"
if docker compose exec -T postgres pg_isready -U "$PGUSER" -d "$PGDB" >/dev/null 2>&1; then
  pass "pg_isready"
  SIZE=$(docker compose exec -T postgres psql -U "$PGUSER" -d "$PGDB" -At -c "select pg_size_pretty(pg_database_size('$PGDB'))" 2>/dev/null)
  echo "  db size: $SIZE"
  docker compose exec -T postgres psql -U "$PGUSER" -d "$PGDB" -c "
    select 'articles' t, count(*) from articles
    union all select 'article_feeds', count(*) from article_feeds
    union all select 'sources', count(*) from sources
    union all select 'therapy_areas', count(*) from therapy_areas;" 2>/dev/null | sed 's/^/  /'
  CHUNKS=$(docker compose exec -T postgres psql -U "$PGUSER" -d "$PGDB" -At -c \
            "select count(*) from timescaledb_information.chunks" 2>/dev/null)
  [[ "${CHUNKS:-0}" -gt 0 ]] && pass "timescaledb chunks: $CHUNKS" \
                             || fail "ZERO hypertable chunks — a restore may have skipped pre/post_restore"
else
  fail "postgres not ready"
fi

sect "Ingestion freshness"
# The check that catches the SILENT failures — /health is 200 through all of them.
A24=$(docker compose exec -T postgres psql -U "$PGUSER" -d "$PGDB" -At -c \
       "select count(*) from articles where created_at > now() - interval '24 hours'" 2>/dev/null)
F24=$(docker compose exec -T postgres psql -U "$PGUSER" -d "$PGDB" -At -c \
       "select count(*) from article_feeds where created_at > now() - interval '24 hours'" 2>/dev/null)
[[ "${A24:-0}" -gt 0 ]] && pass "articles in last 24h: $A24" || fail "NO articles in 24h — up but not ingesting"
[[ "${F24:-0}" -gt 0 ]] && pass "feed memberships in last 24h: $F24" \
                        || warn "no article_feeds rows in 24h — routing may be broken (this was a real past bug)"

sect "Queues"
# `-n 1` is LOAD-BEARING: the Celery broker is redis DB **1**
# (CELERY_BROKER_URL=redis://redis:6379/1). Without it redis-cli talks to DB 0
# and every llen returns 0 — which is how a 13,170-deep `crawl` backlog stayed
# invisible here through the whole 2026-08-07 8-hour-lag incident.
for q in crawl extract crawl_low filter enrich dispatch ctgov live_interim live_final; do
  n=$(docker compose exec -T redis redis-cli -n 1 llen "$q" 2>/dev/null | tr -d '\r')
  printf '  %-14s %s\n' "$q" "${n:-?}"
  [[ "${n:-0}" -gt 5000 ]] && fail "queue $q depth ${n} > 5000"
done

sect "Scheduler"
if docker compose logs --since 30m celery_beat 2>/dev/null | grep -q .; then
  pass "celery_beat produced log output in the last 30m"
else
  fail "celery_beat silent for 30m"
fi
BEATS=$(docker compose ps --format '{{.Service}}' | grep -c '^celery_beat$')
[[ "$BEATS" -eq 1 ]] && pass "exactly one celery_beat (BC-6)" || fail "$BEATS celery_beat instances — periodic tasks will double-fire"

sect "Resources"
df -h / /var/lib/docker 2>/dev/null | sed 's/^/  /'
for mnt in / /var/lib/docker; do
  [[ -d "$mnt" ]] || continue
  pct=$(df -P "$mnt" | awk 'NR==2{gsub("%","",$5);print $5}')
  [[ "${pct:-0}" -lt 85 ]] && pass "disk $mnt ${pct}%" || fail "disk $mnt ${pct}% (>=85%)"
done
free -h | sed 's/^/  /'
MEMPCT=$(free | awk '/^Mem:/{printf "%d", $3/$2*100}')
[[ "$MEMPCT" -lt 90 ]] && pass "memory ${MEMPCT}%" || fail "memory ${MEMPCT}%"

sect "Security posture"
OPEN=$(ss -tlnH 2>/dev/null | awk '{print $4}' | grep -vE '^(127\.0\.0\.1|\[::1\])' | grep -oE '[0-9]+$' | sort -un | tr '\n' ' ')
if [[ -z "${OPEN// /}" || "${OPEN// /}" == "22" ]]; then
  pass "no non-loopback listeners except ssh (${OPEN:-none})"
else
  fail "non-loopback listeners on: $OPEN  — every service port must be 127.0.0.1-bound"
fi
if systemctl list-unit-files cloudflared.service >/dev/null 2>&1; then
  systemctl is-active --quiet cloudflared && pass "cloudflared active" || fail "cloudflared not active"
fi
[[ "$(stat -c %a "$COMPOSE_DIR/.env" 2>/dev/null)" == "600" ]] && pass ".env mode 600" || warn ".env is not mode 600"

sect "Timers"
systemctl list-timers 'ci-*' --no-pager 2>/dev/null | head -8 | sed 's/^/  /'

sect "Backups"
# MUST be $BACKUP_DIR, not a hardcoded path. Staging and production run on the
# same host; when this read /var/backups/ci unconditionally, a staging
# pre-deploy backup would satisfy PRODUCTION's RPO check and the monitoring
# would report "last backup 2h ago — PASS" about the wrong database.
LAST=$(find "$BACKUP_DIR" -maxdepth 1 -type d -name '2*' 2>/dev/null | sort | tail -1)
if [[ -n "$LAST" ]]; then
  AGE_H=$(( ( $(date +%s) - $(stat -c %Y "$LAST") ) / 3600 ))
  [[ "$AGE_H" -lt 30 ]] && pass "last backup ${AGE_H}h ago ($(basename "$LAST")) in $BACKUP_DIR" \
                        || fail "last backup ${AGE_H}h ago — RPO breached"
else
  fail "no backups found in $BACKUP_DIR"
fi

echo
[[ $FAILED -eq 0 ]] && { printf '\033[1;32mALL CHECKS PASSED\033[0m\n'; exit 0; }
printf '\033[1;31mONE OR MORE CHECKS FAILED\033[0m — see 10-observability-and-runbooks.md §3\n'; exit 1

#!/usr/bin/env bash
# diag.sh - gather everything needed to understand what is wrong. READ-ONLY.
#
#   CI_ENV=prod    bash diag.sh                 # investigate production
#   CI_ENV=staging bash diag.sh                 # investigate staging
#   CI_ENV=prod    bash diag.sh --logs 500      # deeper log tail (default 120)
#   CI_ENV=prod    bash diag.sh --save          # also write a timestamped report
#   CI_ENV=prod    bash diag.sh --service api   # focus the log section on one service
#
# WHY THIS EXISTS
#   `health.sh` answers "is it broken?" with PASS/FAIL. This answers the next
#   question - "what is actually happening?" - by collecting the evidence in one
#   pass so you can read it, or paste it to the other developer.
#
#   The runbooks in DOCS/vm-migration/10-observability-and-runbooks.md interleave
#   inspection with remediation: `docker system prune -af`, `systemctl restart`,
#   `docker compose up -d`. That file even has to warn "Never `docker system
#   prune --volumes`. That deletes the database." During an incident, at the exact
#   moment judgement is worst, following a runbook top-to-bottom puts a
#   database-destroying command one flag away from a diagnostic one.
#
#   So: this script NEVER mutates. No start, stop, restart, prune, up, down,
#   rm, deploy, or write of any kind. Every command is an observation. You can
#   hand it to anyone, run it on production during an outage, and the worst case
#   is that it tells you nothing useful.
#
#   Read the evidence FIRST, decide SECOND, and only then reach for the runbook's
#   remediation step deliberately, knowing why.
#
# WHAT IT WILL NOT DO
#   It will not fix anything. That is the point. If you want it to also restart a
#   container, resist - a separate, deliberate command with your full attention on
#   it is safer than a fix buried in the middle of a diagnostic dump.

set -uo pipefail

# Config FIRST, then defaults - same ordering rule as deploy.sh/health.sh: the
# conf must not silently override an explicitly-passed COMPOSE_DIR.
CI_ENV="${CI_ENV:-prod}"
for f in "/etc/ci/${CI_ENV}.conf" /etc/ci/ci.conf; do
  if [[ -f "$f" ]]; then . "$f"; break; fi
done

: "${APP_ROOT:=/opt/ci-scientists}"
: "${HEALTH_URL:=http://localhost:8000/health}"
: "${PUBLIC_URL:=}"
: "${BACKUP_DIR:=/var/backups/ci}"
COMPOSE_DIR="${COMPOSE_DIR:-$APP_ROOT/pharma_ci}"

LOG_LINES=120
ONE_SERVICE=""
SAVE=0
# `while ... shift`, not `for a in "$@"` + shift: a for-loop iterates a SNAPSHOT
# of the arguments, so shifting inside it desynchronises the loop variable from
# $1 and silently mis-parses the second flag onward.
while [[ $# -gt 0 ]]; do
  case "$1" in
    --logs)      LOG_LINES="${2:-120}"; shift 2 ;;
    --logs=*)    LOG_LINES="${1#*=}"; shift ;;
    --service)   ONE_SERVICE="${2:-}"; shift 2 ;;
    --service=*) ONE_SERVICE="${1#*=}"; shift ;;
    --save)      SAVE=1; shift ;;
    -h|--help)   sed -n '2,30p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *)           echo "unknown flag: $1" >&2; exit 2 ;;
  esac
done
[[ "$LOG_LINES" =~ ^[0-9]+$ ]] || { echo "--logs needs a number, got: $LOG_LINES" >&2; exit 2; }

sect() { printf '\n\033[1;36m======== %s\033[0m\n' "$*"; }
sub()  { printf '\n\033[1m-- %s\033[0m\n' "$*"; }
note() { printf '   \033[2m%s\033[0m\n' "$*"; }

if [[ "$SAVE" -eq 1 ]]; then
  OUT="/tmp/diag-${CI_ENV}-$(date -u +%Y%m%dT%H%M%SZ).txt"
  # umask BEFORE the redirect: `tee` creates the file the instant the redirect is
  # set up, so a umask applied afterwards affects nothing and the report lands
  # -rw-r--r-- in a sticky /tmp that both operators share. A diagnostic report
  # can contain live query text. Create it 600, and chmod as belt-and-braces in
  # case the file already existed.
  umask 077
  : > "$OUT"
  chmod 600 "$OUT" 2>/dev/null || true
  exec > >(tee -a "$OUT") 2>&1
fi

printf '\033[1;35m'
printf 'CI Scientists diagnostics - %s - %s UTC\n' "$CI_ENV" "$(date -u +%FT%TZ)"
printf 'READ-ONLY: this script changes nothing.\n'
printf '\033[0m'

cd "$COMPOSE_DIR" 2>/dev/null || { echo "FATAL: no compose dir at $COMPOSE_DIR"; exit 1; }
# shellcheck disable=SC1091
. ./.env 2>/dev/null || true
PGUSER="${POSTGRES_USER:-postgres}"
PGDB="${POSTGRES_DB:-pharma_ci}"

# ─────────────────────────────────────────────────────────────────────────────
sect "1. WHICH ENVIRONMENT AM I LOOKING AT"
echo "  CI_ENV           : $CI_ENV"
echo "  compose dir      : $COMPOSE_DIR"
echo "  COMPOSE_PROJECT  : ${COMPOSE_PROJECT_NAME:-<unset>}"
echo "  host             : $(hostname)"
echo "  you are          : $(id -un)"
sub "deployed code"
git -C "$APP_ROOT" log -1 --format='  commit  %h  %ad  %s' --date=iso 2>/dev/null || echo "  (not a git repo)"
echo "  branch  $(git -C "$APP_ROOT" rev-parse --abbrev-ref HEAD 2>/dev/null || echo '?')"
TAGS=$(git -C "$APP_ROOT" tag -l 'prod-*' 2>/dev/null | tail -3)
if [[ -n "$TAGS" ]]; then
  echo "  last 3 prod tags:"
  echo "$TAGS" | sed 's/^/    /'
  note "A rollback target is one of those tags. See SOP §10."
elif [[ "$CI_ENV" == "prod" ]]; then
  # Only meaningful on production - the staging tree legitimately has no prod-* tags.
  printf '  \033[1;33mno prod-* tags exist yet\033[0m\n'
  note "deploy.sh tags each production deploy prod-<UTC>, and SOP §10 rolls back by"
  note "deploying one. With none present there is no tag to roll back TO - recovery"
  note "would mean identifying a good commit by hand, under time pressure."
else
  echo "  (no prod-* tags here - expected, this is the $CI_ENV tree)"
fi

# ─────────────────────────────────────────────────────────────────────────────
sect "2. CONTAINERS - what is up, what is not"
docker compose ps --format 'table {{.Service}}\t{{.State}}\t{{.Status}}' 2>/dev/null | sed 's/^/  /'
sub "anything exited or restarting (the interesting ones)"
BAD=$(docker compose ps -a --format '{{.Service}}\t{{.State}}\t{{.Status}}' 2>/dev/null \
      | grep -viE '\srunning\s' || true)
if [[ -n "$BAD" ]]; then
  echo "$BAD" | sed 's/^/  /'
  note "A container in 'Created' (never started) is the classic bad-deploy signature."
  note "A restart loop = it starts, crashes, repeats. Read its logs in section 5."
else
  echo "  (none - every container is running)"
fi
sub "restart counts"
docker ps -a --filter "label=com.docker.compose.project=${COMPOSE_PROJECT_NAME:-}" \
  --format '{{.Names}}' 2>/dev/null | while read -r c; do
  [[ -z "$c" ]] && continue
  n=$(docker inspect -f '{{.RestartCount}}' "$c" 2>/dev/null || echo '?')
  [[ "$n" != "0" && "$n" != "?" ]] && echo "  $c restarted $n time(s)"
done
echo "  (only non-zero shown)"

# ─────────────────────────────────────────────────────────────────────────────
sect "3. IS IT ANSWERING"
if curl -fsS --max-time 5 "$HEALTH_URL" 2>/dev/null; then
  echo ""
  echo "  ^ $HEALTH_URL responded"
else
  echo "  $HEALTH_URL did NOT respond"
  note "API down but Postgres fine is unusual; API down BECAUSE Postgres is down is common."
  note "Check section 6 before assuming the API itself is the problem."
fi
if [[ -n "$PUBLIC_URL" ]]; then
  CODE=$(curl -s -o /dev/null -w '%{http_code}' --max-time 10 "$PUBLIC_URL" 2>/dev/null || echo 000)
  echo "  public $PUBLIC_URL -> $CODE"
  [[ "$CODE" == "000" || "$CODE" == "502" || "$CODE" == "530" ]] && \
    note "502/530/000 with a healthy origin usually means the Cloudflare tunnel, not the app. See section 8."
fi

# ─────────────────────────────────────────────────────────────────────────────
sect "4. RESOURCES - disk is this platform's most frequent outage"
sub "disk"
df -h / /var 2>/dev/null | sed 's/^/  /'
USEPCT=$(df --output=pcent / 2>/dev/null | tail -1 | tr -dc '0-9')
if [[ -n "$USEPCT" && "$USEPCT" -ge 85 ]]; then
  printf '  \033[1;31m*** DISK AT %s%% - Postgres PANICs on a full disk ***\033[0m\n' "$USEPCT"
  note "Recovering from a Postgres disk-full PANIC is far worse than preventing it."
  note "Runbook §3.3 has the safe cleanup commands. Read them, do not improvise."
fi
sub "docker disk usage"
docker system df 2>/dev/null | sed 's/^/  /'
note "Build cache is usually the biggest reclaimable item."
sub "memory"
free -h 2>/dev/null | sed 's/^/  /'
sub "per-container resource use"
docker stats --no-stream --format 'table {{.Name}}\t{{.CPUPerc}}\t{{.MemUsage}}\t{{.MemPerc}}' 2>/dev/null \
  | sed 's/^/  /' | head -20

# ─────────────────────────────────────────────────────────────────────────────
sect "5. LOGS - the last $LOG_LINES lines per service"
if [[ -n "$ONE_SERVICE" ]]; then
  sub "$ONE_SERVICE"
  docker compose logs --tail "$LOG_LINES" --no-color "$ONE_SERVICE" 2>&1 | sed 's/^/  /'
else
  sub "error/exception lines across ALL services (last $LOG_LINES each)"
  docker compose logs --tail "$LOG_LINES" --no-color 2>&1 \
    | grep -iE 'error|exception|traceback|fatal|critical|refused|timeout|killed' \
    | tail -60 | sed 's/^/  /' || echo "  (no error-shaped lines found)"
  note "Nothing here does NOT mean nothing is wrong - some failures are silent."
  note "Use --service <name> to read one service's full log."
  sub "services with recent errors"
  for s in $(docker compose ps --services 2>/dev/null); do
    n=$(docker compose logs --tail "$LOG_LINES" --no-color "$s" 2>&1 \
        | grep -ciE 'error|exception|traceback|fatal|critical' || true)
    [[ "${n:-0}" -gt 0 ]] && printf '  %-22s %s error-ish lines\n' "$s" "$n"
  done
fi

# ─────────────────────────────────────────────────────────────────────────────
sect "6. DATABASE"
if docker compose exec -T postgres pg_isready -U "$PGUSER" -d "$PGDB" 2>/dev/null; then
  sub "size and connections"
  docker compose exec -T postgres psql -U "$PGUSER" -d "$PGDB" -At -c \
    "select 'db size: ' || pg_size_pretty(pg_database_size('$PGDB'))" 2>/dev/null | sed 's/^/  /'
  docker compose exec -T postgres psql -U "$PGUSER" -d "$PGDB" -At -c \
    "select 'connections: ' || count(*) || ' (max ' || setting || ')'
     from pg_stat_activity, pg_settings where name='max_connections' group by setting" 2>/dev/null | sed 's/^/  /'
  sub "longest-running queries (read-only view)"
  docker compose exec -T postgres psql -U "$PGUSER" -d "$PGDB" -c \
    "select pid, state, round(extract(epoch from now()-query_start)) as secs,
            left(regexp_replace(query, '\s+', ' ', 'g'), 70) as query
     from pg_stat_activity
     where state <> 'idle' and query_start is not null
     order by query_start limit 5" 2>/dev/null | sed 's/^/  /'
  note "A query running for thousands of seconds can block others. Do not kill it without understanding it."
else
  echo "  pg_isready FAILED - Postgres is not accepting connections"
  note "Check disk first (section 4). A full disk PANICs Postgres."
  note "Do NOT delete the volume. Read its logs: --service postgres"
fi

# ─────────────────────────────────────────────────────────────────────────────
sect "7. BACKGROUND WORK"
sub "redis / queue depth"
if docker compose exec -T redis redis-cli ping >/dev/null 2>&1; then
  # `-n 1` is LOAD-BEARING — the broker is redis DB 1, not 0. And there is no
  # queue named `celery`: task_default_queue is `filter`. Both mistakes made
  # this section print zeros/nothing while `crawl` sat 13,170 deep (2026-08-07).
  for q in crawl extract crawl_low filter enrich dispatch ctgov live_interim live_final; do
    d=$(docker compose exec -T redis redis-cli -n 1 llen "$q" 2>/dev/null | tr -dc '0-9')
    [[ -n "$d" ]] && printf '  queue %-14s %s\n' "$q" "$d"
  done
  note "A queue in the thousands and climbing means workers are not keeping up."
else
  echo "  redis not answering"
fi
sub "recent article ingestion (is the pipeline alive?)"
docker compose exec -T postgres psql -U "$PGUSER" -d "$PGDB" -At -c \
  "select 'articles last 24h: ' || count(*) from articles where created_at > now() - interval '24 hours'" 2>/dev/null \
  | sed 's/^/  /' || echo "  (query failed)"

# Report what celery_beat is ACTUALLY doing rather than asserting the policy.
# An earlier version of this script stated "staging's beat is off, so 0 articles
# is expected" as fact - and printed it directly under a line showing hundreds of
# articles ingested. A diagnostic that contradicts its own evidence is worse than
# one that stays quiet.
BEAT_STATE=$(docker compose ps --format '{{.Service}} {{.State}}' 2>/dev/null \
             | awk '$1=="celery_beat"{print $2}')
echo "  celery_beat: ${BEAT_STATE:-not present}"
if [[ "$CI_ENV" == "staging" ]]; then
  if [[ "$BEAT_STATE" == "running" ]]; then
    printf '  \033[1;33m*** celery_beat is RUNNING on staging - it is meant to be OFF ***\033[0m\n'
    note "Staging's beat fires PRODUCTION's crawl schedule at production's real sources,"
    note "from this same server's IP. Sustained, that risks those sites rate-limiting or"
    note "blocking the IP, which would degrade PRODUCTION's ingestion, not just staging's."
    note "Someone probably started it for a test and did not stop it (CONTRIBUTING §1)."
    note "Stop it deliberately when you have confirmed nobody is mid-test:"
    note "  cd $COMPOSE_DIR && docker compose stop celery_beat"
  else
    note "Beat is off, as intended on staging - so a low/zero article count here is expected."
  fi
fi

# ─────────────────────────────────────────────────────────────────────────────
sect "8. TUNNEL (how the public URL reaches this box)"
systemctl is-active cloudflared >/dev/null 2>&1 \
  && echo "  cloudflared: active" \
  || echo "  cloudflared: NOT active"
systemctl status cloudflared --no-pager -n 8 2>/dev/null | sed 's/^/  /' || \
  note "(status needs privileges; 'sudo systemctl status cloudflared' shows more)"

# ─────────────────────────────────────────────────────────────────────────────
sect "9. RECENT DEPLOY / OPERATOR ACTIVITY"
sub "deploy lock"
if [[ -e /var/lib/ci/locks/ci-deploy.lock.d ]]; then
  echo "  HELD by: $(cat /var/lib/ci/locks/ci-deploy.lock.d/who 2>/dev/null || echo '?')"
  note "A deploy may be in progress right now - that alone can explain odd behaviour."
else
  echo "  free (no deploy in progress)"
fi
sub "staging claim"
[[ -x /opt/ci/bin/claim.sh ]] && /opt/ci/bin/claim.sh 2>/dev/null | sed 's/^/  /' || echo "  (claim.sh unavailable)"
sub "most recent backups"
ls -lt "$BACKUP_DIR" 2>/dev/null | head -4 | sed 's/^/  /' || echo "  (cannot list $BACKUP_DIR)"
note "Backups live in $BACKUP_DIR for THIS env - prod and staging are separate on purpose."

# ─────────────────────────────────────────────────────────────────────────────
sect "WHAT TO DO NEXT"
cat <<'EOF'
  This script deliberately fixed nothing. Decide, then act:

    runbooks   DOCS/vm-migration/10-observability-and-runbooks.md  (§3.1 API down,
               §3.3 disk, §3.4 Postgres, §3.9 restart loop, ...)
    verdict    CI_ENV=<env> /opt/ci/bin/health.sh     PASS/FAIL summary
    rollback   SOP-BUILD-AND-SHIP.md §10              deploy a previous prod-* tag

  Two things that are never the right reflex:
    - `docker compose down -v`        deletes the database. No undo. Ever.
    - `docker system prune --volumes` same thing, wearing a different hat.

  If you are about to change production and you are not sure: say so to the other
  developer first. Nothing technical coordinates two people who can both deploy.
EOF

if [[ "$SAVE" -eq 1 ]]; then
  printf '\n\033[1;32mSaved to %s\033[0m\n' "${OUT:-?}"
  echo "Share it with: scp <user>@<host>:${OUT:-} ."
fi

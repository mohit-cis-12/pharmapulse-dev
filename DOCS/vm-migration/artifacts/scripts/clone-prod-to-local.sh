#!/usr/bin/env bash
# clone-prod-to-local.sh — pull production data down to the staging laptop, and
# SCRUB it so staging cannot reach a client.
#
# Replaces Clone-ProdToStaging.ps1. Two changes:
#   * the source is now REMOTE (the VM) rather than a sibling stack.
#   * a SCRUB step is added. When prod and staging were the same laptop, a
#     mistake was contained by locality. It no longer is: a staging stack with
#     production SMTP credentials and real client email addresses can send a
#     real email to a real client.
#
# Run from Git Bash on the staging laptop:
#     bash clone-prod-to-local.sh
#     bash clone-prod-to-local.sh --no-scrub    # ONLY for a restore rehearsal
#
# READ-ONLY on production. DESTRUCTIVE on the local staging database.

set -euo pipefail

PROD_HOST="${PROD_HOST:-ci@ci-prod-01}"
PROD_COMPOSE_DIR="${PROD_COMPOSE_DIR:-/opt/ci-scientists/pharma_ci}"
LOCAL_COMPOSE_DIR="${LOCAL_COMPOSE_DIR:-$PWD/pharma_ci}"
WORK="${WORK:-/tmp/ci-clone}"

DO_SCRUB=1
for a in "$@"; do case "$a" in
  --no-scrub) DO_SCRUB=0 ;;
  *) echo "unknown flag: $a" >&2; exit 2 ;;
esac; done

log() { printf '\n\033[1;36m==> %s\033[0m\n' "$*"; }
die() { printf '\033[1;31m[fail] %s\033[0m\n' "$*" >&2; exit 1; }

cd "$LOCAL_COMPOSE_DIR" || die "no local compose dir at $LOCAL_COMPOSE_DIR"

# ── GUARD: never let this run against a stack calling itself production. ─────
PROJ="$(grep -E '^COMPOSE_PROJECT_NAME=' .env | cut -d= -f2 | tr -d '\r')"
case "$PROJ" in
  pharmaci_staging|pharmaci_dev) : ;;
  *) die "local COMPOSE_PROJECT_NAME is '$PROJ' — refusing. This script overwrites the target DB and must only ever target staging/dev." ;;
esac
echo "  target project: $PROJ"

mkdir -p "$WORK"
STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
DUMP="$WORK/prod-$STAMP.dump"

# ── 1. Dump production (read-only) ───────────────────────────────────────────
log "dumping production from $PROD_HOST"
ssh "$PROD_HOST" "cd $PROD_COMPOSE_DIR && docker compose exec -T postgres \
  pg_dump -U postgres -Fc --no-owner --no-privileges pharma_ci" > "$DUMP" \
  || die "remote pg_dump failed"
[[ -s "$DUMP" ]] || die "dump is empty"
echo "  $(du -h "$DUMP" | cut -f1)"

# ── 2. Restore locally, with the TimescaleDB sequence ────────────────────────
log "restoring into local $PROJ"
docker compose up -d postgres
for _ in $(seq 1 40); do
  docker compose exec -T postgres pg_isready -U postgres >/dev/null 2>&1 && break
  sleep 2
done

docker compose stop api celery_worker celery_beat live_worker_interim live_worker_final 2>/dev/null || true

docker compose exec -T postgres psql -U postgres -d pharma_ci -c "SELECT timescaledb_pre_restore();"
docker compose exec -T postgres pg_restore -U postgres -d pharma_ci \
  --clean --if-exists --no-owner --no-privileges -j 4 /dev/stdin < "$DUMP" \
  > "$WORK/restore-$STAMP.log" 2>&1 || echo "[warn] pg_restore reported errors — see $WORK/restore-$STAMP.log"
docker compose exec -T postgres psql -U postgres -d pharma_ci -c "SELECT timescaledb_post_restore();"
docker compose exec -T postgres psql -U postgres -d pharma_ci -c "ANALYZE;" >/dev/null

# ── 3. SCRUB — the step that did not exist before ────────────────────────────
if [[ $DO_SCRUB -eq 1 ]]; then
  log "scrubbing delivery-capable data"
  docker compose exec -T postgres psql -U postgres -d pharma_ci <<'SQL'
-- Client email addresses become unroutable. Internal accounts are kept so you
-- can still log in.
UPDATE users
   SET email = 'staging+' || id || '@invalid.local'
 WHERE email NOT LIKE '%@ciscientists.com';

-- Suppression list is a production artifact; a stale copy in staging produces
-- confusing behaviour.
DELETE FROM email_suppression;

-- Null the provider keys so staging uses ITS OWN keys and cannot silently burn
-- production LLM budget. This is exactly what the July `document`-profile
-- billing incident looked like.
UPDATE ai_model_configs SET api_key = NULL WHERE api_key IS NOT NULL;
SQL
  echo "  scrubbed: user emails, suppression list, provider keys"
else
  echo "[warn] --no-scrub: this database can reach real clients. Do not start the app tier with live SMTP."
fi

# ── 4. Confirm staging cannot send ───────────────────────────────────────────
log "outbound configuration check"
for k in SMTP_HOST SMTP_USER SLACK_WEBHOOK; do
  v="$(grep -E "^$k=" .env 2>/dev/null | cut -d= -f2- | tr -d '\r')"
  if [[ -n "$v" ]]; then
    echo "  !! $k is SET in staging .env — blank it, or staging can contact the outside world"
  else
    echo "  ok  $k blank"
  fi
done
# ENCRYPTION_KEY must MATCH production or every encrypted column in the restored
# dump is undecryptable — an afternoon lost to a confusing error.
grep -qE '^ENCRYPTION_KEY=\S' .env \
  && echo "  ok  ENCRYPTION_KEY set (must equal production's)" \
  || echo "  !! ENCRYPTION_KEY blank — encrypted columns will not decrypt"

# ── 5. Restart ───────────────────────────────────────────────────────────────
log "restarting local app tier"
docker compose up -d --no-deps api celery_worker celery_beat

docker compose exec -T postgres psql -U postgres -d pharma_ci -c "
  select 'articles' t, count(*) from articles
  union all select 'article_feeds', count(*) from article_feeds
  union all select 'users', count(*) from users;"

rm -f "$DUMP"
log "clone complete -> $PROJ"

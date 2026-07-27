#!/usr/bin/env bash
# restore.sh — restore a Postgres backup produced by backup.sh.
#
# Replaces Restore-Production.ps1, and FIXES A LATENT BUG IN IT:
#
#   The database is TimescaleDB (image timescale/timescaledb-ha:pg16) with
#   hypertables (source_crawl_runs, llm_usage). A plain pg_restore against a
#   TimescaleDB database APPEARS to succeed while leaving hypertable chunk
#   metadata inconsistent. The restore must be wrapped in
#   timescaledb_pre_restore() / timescaledb_post_restore(), and the chunk count
#   must be verified afterwards.
#
#   If you have ever test-restored on the Windows box and thought it fine,
#   re-check `select count(*) from timescaledb_information.chunks`.
#
# DESTRUCTIVE: overwrites the target database.
#
#   bash restore.sh /var/backups/ci/2026...._nightly/pharma_ci.dump
#   bash restore.sh <dump> --target-db pharma_ci_scratch     # safe rehearsal
#   bash restore.sh <dump> --i-understand-this-is-production # required for prod

set -euo pipefail

# Config FIRST. This script DROPS AND REWRITES A DATABASE, so getting the target
# wrong is the worst possible outcome: COMPOSE_DIR used to be computed from
# APP_ROOT *before* the conf was sourced, and the conf clobbered command-line
# vars — so `APP_ROOT=/opt/ci-scientists-staging restore.sh` could have restored
# a dump straight into PRODUCTION. See the note in deploy.sh.
CI_ENV="${CI_ENV:-prod}"
for f in "/etc/ci/${CI_ENV}.conf" /etc/ci/ci.conf; do
  if [[ -f "$f" ]]; then . "$f"; break; fi
done

: "${APP_ROOT:=/opt/ci-scientists}"
: "${PG_CONTAINER:=postgres}"
# JOBS=1, NOT 4. A parallel pg_restore races TimescaleDB's own catalog tables:
# `chunk` is COPY'd before the `hypertable` rows it references are committed, so
# the restore reports only FK errors on _timescaledb_catalog and otherwise looks
# fine — while articles lands EMPTY. Observed for real on 2026-07-27: -j4 gave
# 0 articles and 0 hypertable chunks; the identical dump at -j1 gave 19,422 rows
# and 4 populated hypertables. Serial is slower and correct.
: "${JOBS:=1}"
COMPOSE_DIR="${COMPOSE_DIR:-$APP_ROOT/pharma_ci}"

DUMP=""; TARGET_DB=""; CONFIRMED=0
while [[ $# -gt 0 ]]; do case "$1" in
  --target-db) TARGET_DB="$2"; shift 2 ;;
  --i-understand-this-is-production) CONFIRMED=1; shift ;;
  -*) echo "unknown flag: $1" >&2; exit 2 ;;
  *)  DUMP="$1"; shift ;;
esac; done

log() { printf '\n\033[1;36m==> %s\033[0m\n' "$*"; }
die() { printf '\033[1;31m[fail] %s\033[0m\n' "$*" >&2; exit 1; }

[[ -n "$DUMP" && -f "$DUMP" ]] || die "usage: bash restore.sh <dump-file> [--target-db NAME]"

cd "$COMPOSE_DIR" || die "no compose dir"
. ./.env 2>/dev/null || true
PGUSER="${POSTGRES_USER:-postgres}"
PROD_DB="${POSTGRES_DB:-pharma_ci}"
TARGET_DB="${TARGET_DB:-$PROD_DB}"

if [[ "$TARGET_DB" == "$PROD_DB" && $CONFIRMED -eq 0 ]]; then
  cat >&2 <<EOF

  REFUSING: target is the PRODUCTION database '$PROD_DB'.

  Rehearse into a scratch database first:
      bash restore.sh "$DUMP" --target-db ${PROD_DB}_scratch

  If you really mean production, re-run with:
      --i-understand-this-is-production

EOF
  exit 1
fi

# ── 0. Verify the dump before touching anything ─────────────────────────────
log "verifying dump"
# Copy the dump INTO the container rather than streaming it to /dev/stdin.
# pg_restore cannot read a custom-format archive from /dev/stdin here — it needs
# a seekable file and fails with "did not find magic string in file header",
# even though the pipe itself is byte-perfect (verified by checksumming a
# round-trip through the same exec). Observed 2026-07-27.
docker compose cp "$DUMP" "$PG_CONTAINER:/tmp/restore_in.dump"
docker compose exec -T "$PG_CONTAINER" pg_restore --list /tmp/restore_in.dump > /tmp/toc.txt \
  || die "dump is not readable by pg_restore — do not proceed"
echo "  $(wc -l < /tmp/toc.txt) objects in TOC"

SET_DIR="$(dirname "$DUMP")"
if [[ -f "$SET_DIR/SHA256SUMS" ]]; then
  ( cd "$SET_DIR" && sha256sum --quiet -c SHA256SUMS ) \
    && echo "  checksums ok" || die "CHECKSUM MISMATCH — the backup set is corrupt"
fi
[[ -f "$SET_DIR/rowcounts.csv" ]] && { echo "  expected row counts:"; sed 's/^/    /' "$SET_DIR/rowcounts.csv"; }

# ── 1. Create the target if it does not exist ────────────────────────────────
if ! docker compose exec -T "$PG_CONTAINER" psql -U "$PGUSER" -lqt | cut -d\| -f1 | grep -qw "$TARGET_DB"; then
  log "creating database $TARGET_DB"
  docker compose exec -T "$PG_CONTAINER" createdb -U "$PGUSER" "$TARGET_DB"
  # The dump carries the schema, but the extensions must pre-exist at the
  # versions the dump expects.
  docker compose exec -T "$PG_CONTAINER" psql -U "$PGUSER" -d "$TARGET_DB" \
    -c "CREATE EXTENSION IF NOT EXISTS timescaledb; CREATE EXTENSION IF NOT EXISTS vector;"
fi

# ── 2. Stop the app tier so nothing writes mid-restore ───────────────────────
if [[ "$TARGET_DB" == "$PROD_DB" ]]; then
  log "stopping app tier"
  docker compose stop api celery_worker celery_beat live_worker_interim live_worker_final flower || true
fi

# ── 3. THE TIMESCALEDB SEQUENCE ──────────────────────────────────────────────
log "timescaledb_pre_restore()"
docker compose exec -T "$PG_CONTAINER" psql -U "$PGUSER" -d "$TARGET_DB" \
  -c "SELECT timescaledb_pre_restore();"

log "pg_restore -> $TARGET_DB"
LOG="/var/log/ci/restore-$(date -u +%Y%m%dT%H%M%SZ).log"
set +e
docker compose exec -T "$PG_CONTAINER" pg_restore -U "$PGUSER" -d "$TARGET_DB" \
  --clean --if-exists --no-owner --no-privileges -j "$JOBS" /tmp/restore_in.dump \
  > "$LOG" 2>&1
RC=$?
set -e

# post_restore MUST run even if pg_restore reported errors, or the database is
# left in restoring mode. It reconnects, so it is its own psql session.
log "timescaledb_post_restore()"
docker compose exec -T "$PG_CONTAINER" psql -U "$PGUSER" -d "$TARGET_DB" \
  -c "SELECT timescaledb_post_restore();"

# pg_restore routinely reports benign errors for objects it could not drop.
# Filter those, show the rest, and make the operator look.
REAL_ERRORS=$(grep -icE '^pg_restore: error' "$LOG" 2>/dev/null || true)
if [[ "${REAL_ERRORS:-0}" -gt 0 ]]; then
  echo
  echo "  pg_restore reported $REAL_ERRORS error line(s). Non-benign ones:"
  grep -iE '^pg_restore: error' "$LOG" \
    | grep -viE 'does not exist|already exists' | head -30 | sed 's/^/    /'
  echo "  full log: $LOG"
fi
[[ $RC -eq 0 ]] || echo "[warn] pg_restore exit=$RC — read $LOG before trusting this restore"

log "ANALYZE"
docker compose exec -T "$PG_CONTAINER" psql -U "$PGUSER" -d "$TARGET_DB" -c "ANALYZE;" >/dev/null

# ── 4. Verify ────────────────────────────────────────────────────────────────
log "verification"
docker compose exec -T "$PG_CONTAINER" psql -U "$PGUSER" -d "$TARGET_DB" -c "
  select 'articles' t, count(*) from articles
  union all select 'article_feeds', count(*) from article_feeds
  union all select 'sources',       count(*) from sources
  union all select 'users',         count(*) from users
  union all select 'therapy_areas', count(*) from therapy_areas;"

# THE test that proves the TimescaleDB dance worked. If source_crawl_runs has
# rows but this is empty, the restore is broken — start over.
echo "  hypertable chunks (must be non-empty if source_crawl_runs has rows):"
docker compose exec -T "$PG_CONTAINER" psql -U "$PGUSER" -d "$TARGET_DB" -c "
  select hypertable_name, count(*) as chunks
    from timescaledb_information.chunks group by 1 order by 1;"

if [[ "$TARGET_DB" == "$PROD_DB" ]]; then
  log "restarting app tier"
  docker compose up -d --no-deps api celery_worker celery_beat flower \
                                 live_worker_interim live_worker_final
  echo
  echo "  NEXT: verify a stored provider key still decrypts (ENCRYPTION_KEY must match"
  echo "        the source environment) — see 06-data-migration-and-cutover.md §3c."
fi

log "restore complete -> $TARGET_DB"

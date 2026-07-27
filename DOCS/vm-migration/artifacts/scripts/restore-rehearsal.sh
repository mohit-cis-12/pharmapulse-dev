#!/usr/bin/env bash
# restore-rehearsal.sh — prove, monthly and automatically, that the backups
# actually restore.
#
# There is no Windows equivalent. That is the point: today's backup posture is
# nightly pg_dump with no verified restore, which means the RTO number is a
# guess. An untested backup is not a backup.
#
# Restores the most recent backup into a SCRATCH database on the same Postgres
# instance, verifies it, records the timing, and drops the scratch DB. Production
# is never touched.
#
#   bash restore-rehearsal.sh
#   bash restore-rehearsal.sh --keep      # leave the scratch DB for inspection
#
# Wire to a monthly systemd timer with OnFailure=ci-alert@%n.service.
# A failure here is effectively a RED alert: your recovery path is unproven.

set -euo pipefail

# Config FIRST — see deploy.sh. Rehearsing against the wrong environment's
# backups proves nothing about the one you care about.
CI_ENV="${CI_ENV:-prod}"
for f in "/etc/ci/${CI_ENV}.conf" /etc/ci/ci.conf; do
  if [[ -f "$f" ]]; then . "$f"; break; fi
done

: "${APP_ROOT:=/opt/ci-scientists}"
: "${BACKUP_DIR:=/var/backups/ci}"
COMPOSE_DIR="${COMPOSE_DIR:-$APP_ROOT/pharma_ci}"
SCRATCH_DB="${SCRATCH_DB:-pharma_ci_rehearsal}"
REPORT="${LOG_DIR:-/var/log/ci}/restore-rehearsal.log"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"


KEEP=0
for a in "$@"; do [[ "$a" == "--keep" ]] && KEEP=1; done

log() { printf '\n\033[1;36m==> %s\033[0m\n' "$*"; }
die() { printf '\033[1;31m[fail] %s\033[0m\n' "$*" >&2
        bash "$SCRIPT_DIR/alert.sh" "RESTORE REHEARSAL FAILED" "$*" 2>/dev/null || true
        exit 1; }

cd "$COMPOSE_DIR" || die "no compose dir"
. ./.env 2>/dev/null || true
PGUSER="${POSTGRES_USER:-postgres}"

START=$(date +%s)

# ── 1. Most recent backup ────────────────────────────────────────────────────
SET_DIR="$(find "$BACKUP_DIR" -maxdepth 1 -type d -name '2*' | sort | tail -1)"
[[ -n "$SET_DIR" ]] || die "no backup sets found in $BACKUP_DIR"
DUMP="$SET_DIR/pharma_ci.dump"
[[ -f "$DUMP" ]] || die "no dump in $SET_DIR"

AGE_H=$(( ( $(date +%s) - $(stat -c %Y "$DUMP") ) / 3600 ))
log "rehearsing $(basename "$SET_DIR")  (${AGE_H}h old, $(du -h "$DUMP" | cut -f1))"
[[ "$AGE_H" -lt 48 ]] || die "newest backup is ${AGE_H}h old — the nightly backup is not running"

# ── 2. Checksums ─────────────────────────────────────────────────────────────
if [[ -f "$SET_DIR/SHA256SUMS" ]]; then
  ( cd "$SET_DIR" && sha256sum --quiet -c SHA256SUMS ) || die "CHECKSUM MISMATCH — backup set is corrupt"
  echo "  checksums ok"
fi

# ── 3. Restore into scratch ──────────────────────────────────────────────────
log "restoring into $SCRATCH_DB"
docker compose exec -T postgres dropdb -U "$PGUSER" --if-exists "$SCRATCH_DB"
docker compose exec -T postgres createdb -U "$PGUSER" "$SCRATCH_DB"
docker compose exec -T postgres psql -U "$PGUSER" -d "$SCRATCH_DB" \
  -c "CREATE EXTENSION IF NOT EXISTS timescaledb; CREATE EXTENSION IF NOT EXISTS vector;" >/dev/null

RESTORE_START=$(date +%s)
# -j 1 and a real file path, not -j 4 and /dev/stdin. Both were proven wrong on
# 2026-07-27: pg_restore cannot read a custom-format archive from /dev/stdin
# ("did not find magic string in file header"), and a parallel restore races
# TimescaleDB's catalog so `articles` and the chunk count both come back 0 —
# which this script's own check at "timescale_chunks=0" would then misreport as
# a broken pre/post_restore sequence. Identical dump: -j4 => 0 rows, -j1 => 19,422.
docker compose cp "$DUMP" "postgres:/tmp/rehearsal_in.dump"
docker compose exec -T postgres psql -U "$PGUSER" -d "$SCRATCH_DB" -c "SELECT timescaledb_pre_restore();" >/dev/null
docker compose exec -T postgres pg_restore -U "$PGUSER" -d "$SCRATCH_DB" \
  --clean --if-exists --no-owner --no-privileges -j "${JOBS:-1}" /tmp/rehearsal_in.dump \
  > /tmp/rehearsal-restore.log 2>&1 || true
docker compose exec -T postgres psql -U "$PGUSER" -d "$SCRATCH_DB" -c "SELECT timescaledb_post_restore();" >/dev/null
RESTORE_SECS=$(( $(date +%s) - RESTORE_START ))

# ── 4. Verify ────────────────────────────────────────────────────────────────
log "verifying"
q() { docker compose exec -T postgres psql -U "$PGUSER" -d "$SCRATCH_DB" -At -c "$1" 2>/dev/null | tr -d '\r'; }

ART=$(q "select count(*) from articles")
FEE=$(q "select count(*) from article_feeds")
SRC=$(q "select count(*) from sources")
USR=$(q "select count(*) from users")
TAS=$(q "select count(*) from therapy_areas")
CHU=$(q "select count(*) from timescaledb_information.chunks")
SIZ=$(q "select pg_size_pretty(pg_database_size('$SCRATCH_DB'))")

printf '  articles=%s feeds=%s sources=%s users=%s therapy_areas=%s chunks=%s size=%s\n' \
  "$ART" "$FEE" "$SRC" "$USR" "$TAS" "$CHU" "$SIZ"

FAILS=""
[[ "${ART:-0}" -gt 0 ]]  || FAILS="$FAILS articles=0"
[[ "${SRC:-0}" -gt 0 ]]  || FAILS="$FAILS sources=0"
[[ "${USR:-0}" -gt 0 ]]  || FAILS="$FAILS users=0"
[[ "${TAS:-0}" -gt 0 ]]  || FAILS="$FAILS therapy_areas=0"
# The check that proves the TimescaleDB pre/post_restore sequence worked.
[[ "${CHU:-0}" -gt 0 ]]  || FAILS="$FAILS timescale_chunks=0(PRE/POST_RESTORE_BROKEN)"

# Compare against the row counts captured at backup time, if present.
if [[ -f "$SET_DIR/rowcounts.csv" ]]; then
  EXP_ART=$(grep '^articles,' "$SET_DIR/rowcounts.csv" | cut -d, -f2)
  if [[ -n "${EXP_ART:-}" && "$EXP_ART" != "$ART" ]]; then
    FAILS="$FAILS articles_mismatch(expected=$EXP_ART got=$ART)"
  fi
fi

# ── 5. Clean up ──────────────────────────────────────────────────────────────
[[ $KEEP -eq 0 ]] && docker compose exec -T postgres dropdb -U "$PGUSER" --if-exists "$SCRATCH_DB"

TOTAL=$(( $(date +%s) - START ))
LINE="$(date -u +%Y-%m-%dT%H:%M:%SZ) set=$(basename "$SET_DIR") restore_s=$RESTORE_SECS total_s=$TOTAL articles=$ART chunks=$CHU result=$([[ -z "$FAILS" ]] && echo PASS || echo FAIL)"
mkdir -p "$(dirname "$REPORT")"; echo "$LINE" >> "$REPORT"

if [[ -n "$FAILS" ]]; then
  die "REHEARSAL FAILED:$FAILS

Recovery path is UNPROVEN. See 10-observability-and-runbooks.md §3.12.
restore log: /tmp/rehearsal-restore.log
$LINE"
fi

log "PASS — restored in ${RESTORE_SECS}s (total ${TOTAL}s)"
echo "  This is your measured RTO floor for the database step."
echo "  History: $REPORT"

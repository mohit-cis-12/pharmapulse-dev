#!/usr/bin/env bash
# backup.sh — nightly production backup: Postgres + MinIO objects.
#
# Replaces Backup-Production.ps1. Two deliberate differences:
#   * destination is S3-compatible object storage, NOT a synced/shared folder.
#     OneDrive's shared-by-default behaviour is exactly how the July API-key
#     exposure happened; backups must not inherit that property.
#   * the dump is VERIFIED readable (`pg_restore --list`) before success is
#     declared. An unreadable dump that reports success is worse than no backup.
#
#   bash backup.sh                    # full: DB + objects, then prune
#   bash backup.sh --tag predeploy    # label this set
#   bash backup.sh --db-only          # skip the object mirror
#
# READ-ONLY on production. Exits non-zero on any failure so systemd OnFailure fires.

set -euo pipefail

# Config FIRST (see deploy.sh): COMPOSE_DIR must be derived from the APP_ROOT the
# conf actually sets, and `: "${VAR:=...}"` keeps explicit env vars winning.
# BACKUP_DIR in particular MUST differ per environment — staging writing into
# production's backup dir makes health.sh's RPO check report on the wrong DB.
CI_ENV="${CI_ENV:-prod}"
for f in "/etc/ci/${CI_ENV}.conf" /etc/ci/ci.conf; do
  if [[ -f "$f" ]]; then . "$f"; break; fi
done

: "${APP_ROOT:=/opt/ci-scientists}"
: "${BACKUP_DIR:=/var/backups/ci}"
: "${RETENTION_DAYS:=14}"
: "${PG_CONTAINER:=postgres}"
COMPOSE_DIR="${COMPOSE_DIR:-$APP_ROOT/pharma_ci}"

# Set these in /etc/ci/<env>.conf:
#   REMOTE_ALIAS=b2            # an `mc alias` or `rclone remote` you configured
#   REMOTE_BUCKET=ci-backups
#   MINIO_BUCKETS="pharma-raw pharma-pdfs pharma-shots"
# Staging deliberately leaves these blank: no off-box copy, no object mirror.
: "${REMOTE_ALIAS:=}"
: "${REMOTE_BUCKET:=}"
: "${MINIO_BUCKETS:=}"

TAG="nightly"; DB_ONLY=0
while [[ $# -gt 0 ]]; do case "$1" in
  --tag) TAG="$2"; shift 2 ;;
  --db-only) DB_ONLY=1; shift ;;
  *) echo "unknown flag: $1" >&2; exit 2 ;;
esac; done

STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
SET_DIR="$BACKUP_DIR/${STAMP}_${TAG}"

log() { printf '\033[1;36m==> %s\033[0m\n' "$*"; }
die() { printf '\033[1;31m[fail] %s\033[0m\n' "$*" >&2; exit 1; }

cd "$COMPOSE_DIR" || die "no compose dir at $COMPOSE_DIR"
. ./.env 2>/dev/null || true
PGDB="${POSTGRES_DB:-pharma_ci}"
PGUSER="${POSTGRES_USER:-postgres}"

mkdir -p "$SET_DIR"

# ── Free-space guard. A backup that fills the disk causes the outage it was
#    meant to protect against — this platform has had three disk-fill outages.
AVAIL_MB=$(df -Pm "$BACKUP_DIR" | awk 'NR==2{print $4}')
[[ "$AVAIL_MB" -gt 5120 ]] || die "only ${AVAIL_MB}MB free at $BACKUP_DIR — refusing to run"

# ── 1. Postgres ──────────────────────────────────────────────────────────────
log "pg_dump $PGDB"
DUMP="$SET_DIR/pharma_ci.dump"
docker compose exec -T "$PG_CONTAINER" \
  pg_dump -U "$PGUSER" -Fc --no-owner --no-privileges "$PGDB" > "$DUMP" \
  || die "pg_dump failed"

[[ -s "$DUMP" ]] || die "dump is empty"

# VERIFY: a custom-format dump that pg_restore cannot list is not a backup.
# Copy in rather than streaming to /dev/stdin: pg_restore needs a seekable file
# and fails with "did not find magic string in file header" otherwise, which
# would have condemned every good backup as unrestorable. Proven 2026-07-27.
log "verifying dump is readable"
docker compose cp "$DUMP" "$PG_CONTAINER:/tmp/verify_in.dump"
docker compose exec -T "$PG_CONTAINER" pg_restore --list /tmp/verify_in.dump > "$SET_DIR/toc.txt" \
  || die "pg_restore --list failed — THE DUMP IS NOT RESTORABLE"
docker compose exec -T "$PG_CONTAINER" rm -f /tmp/verify_in.dump 2>/dev/null || true
OBJECTS=$(wc -l < "$SET_DIR/toc.txt")
[[ "$OBJECTS" -gt 50 ]] || die "dump TOC has only $OBJECTS entries — suspiciously small"
echo "  ok: $(du -h "$DUMP" | cut -f1), $OBJECTS objects in TOC"

# Row counts alongside the dump, so a future restore can be checked against
# what was actually true at backup time rather than against a doc.
docker compose exec -T "$PG_CONTAINER" psql -U "$PGUSER" -d "$PGDB" -At -F, -c "
  select 'articles',       count(*) from articles
  union all select 'article_feeds', count(*) from article_feeds
  union all select 'sources',       count(*) from sources
  union all select 'users',         count(*) from users
  union all select 'therapy_areas', count(*) from therapy_areas;
" > "$SET_DIR/rowcounts.csv" 2>/dev/null || echo "[warn] rowcount snapshot failed (non-fatal)"

# ── 2. MinIO objects ─────────────────────────────────────────────────────────
if [[ $DB_ONLY -eq 0 && -n "$MINIO_BUCKETS" ]]; then
  if command -v mc >/dev/null 2>&1; then
    log "mirroring object store"
    for b in $MINIO_BUCKETS; do
      mc mirror --overwrite --quiet "local/$b" "$SET_DIR/objects/$b" \
        || echo "[warn] mirror of $b failed (non-fatal — DB backup stands)"
    done
  else
    echo "[warn] mc not installed — skipping object mirror"
  fi
fi

# ── 3. Manifest ──────────────────────────────────────────────────────────────
( cd "$SET_DIR" && find . -type f ! -name SHA256SUMS -exec sha256sum {} + > SHA256SUMS )
cat > "$SET_DIR/manifest.txt" <<EOF
host        $(hostname)
timestamp   $STAMP
tag         $TAG
git         $(cd "$APP_ROOT" && git rev-parse --short HEAD 2>/dev/null || echo unknown)
pg_version  $(docker compose exec -T "$PG_CONTAINER" psql -U "$PGUSER" -d "$PGDB" -At -c 'show server_version' 2>/dev/null || echo unknown)
db_size     $(docker compose exec -T "$PG_CONTAINER" psql -U "$PGUSER" -d "$PGDB" -At -c "select pg_size_pretty(pg_database_size('$PGDB'))" 2>/dev/null || echo unknown)
set_size    $(du -sh "$SET_DIR" | cut -f1)
EOF
cat "$SET_DIR/manifest.txt" | sed 's/^/  /'

# ── 4. Off-box copy ──────────────────────────────────────────────────────────
# Use WRITE-ONLY credentials here. If this host is compromised, an attacker with
# delete rights on the backup bucket removes your only recovery path.
if [[ -n "$REMOTE_ALIAS" && -n "$REMOTE_BUCKET" ]]; then
  log "uploading to $REMOTE_ALIAS/$REMOTE_BUCKET"
  if command -v mc >/dev/null 2>&1; then
    mc mirror --quiet "$SET_DIR" "$REMOTE_ALIAS/$REMOTE_BUCKET/$(hostname)/${STAMP}_${TAG}" \
      || die "off-box upload FAILED — a local-only backup does not survive host loss"
  elif command -v rclone >/dev/null 2>&1; then
    rclone copy "$SET_DIR" "$REMOTE_ALIAS:$REMOTE_BUCKET/$(hostname)/${STAMP}_${TAG}" \
      || die "off-box upload FAILED"
  else
    die "neither mc nor rclone installed, but a remote is configured"
  fi
else
  echo "[warn] no REMOTE_ALIAS/REMOTE_BUCKET in /etc/ci/ci.conf — LOCAL BACKUP ONLY."
  echo "[warn] this does not protect against host loss. Configure a remote."
fi

# ── 5. Prune local sets ──────────────────────────────────────────────────────
log "pruning local sets older than ${RETENTION_DAYS}d"
find "$BACKUP_DIR" -maxdepth 1 -type d -name '2*_*' -mtime "+$RETENTION_DAYS" \
  -print -exec rm -rf {} + 2>/dev/null || true

log "backup complete: $SET_DIR"

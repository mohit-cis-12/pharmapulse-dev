#!/usr/bin/env bash
# deploy.sh — deploy the current main branch to this host.
#
# Replaces the deploy half of Start-Public-Server.ps1 and
# Promote-StagingToProduction.ps1.
#
#   bash deploy.sh                 # pull main, back up, build, migrate, restart
#   bash deploy.sh --no-pull       # deploy the working tree as-is
#   bash deploy.sh --no-build      # skip the image build (config-only change)
#   bash deploy.sh --skip-backup   # DANGEROUS. Only for a first deploy on an empty DB.
#
# WHY THIS EXISTS RATHER THAN `docker compose up -d --build`:
#
#   The `init` service runs `alembic upgrade head` plus 112 python scripts and
#   takes ~10 minutes. api / celery_worker / celery_beat / both live workers all
#   declare `depends_on: init: condition: service_completed_successfully`. A plain
#   `docker compose up` therefore blocks for ten minutes and can leave the app
#   tier in `Created` -- which in this project has already produced a production
#   blip. So: run init explicitly, watch it, THEN start services with --no-deps.
#
#   The permanent fix is BC-7 (02-target-topology.md): take init out of
#   depends_on entirely. Until then, this script is the workaround.

set -euo pipefail

APP_ROOT="${APP_ROOT:-/opt/ci-scientists}"
COMPOSE_DIR="$APP_ROOT/pharma_ci"
BRANCH="${BRANCH:-main}"
HEALTH_URL="${HEALTH_URL:-http://localhost:8000/health}"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

[[ -f /etc/ci/ci.conf ]] && . /etc/ci/ci.conf

DO_PULL=1; DO_BUILD=1; DO_BACKUP=1
for a in "$@"; do case "$a" in
  --no-pull)     DO_PULL=0 ;;
  --no-build)    DO_BUILD=0 ;;
  --skip-backup) DO_BACKUP=0 ;;
  *) echo "unknown flag: $a" >&2; exit 2 ;;
esac; done

log()  { printf '\n\033[1;36m==> %s\033[0m\n' "$*"; }
die()  { printf '\033[1;31m[fail] %s\033[0m\n' "$*" >&2; exit 1; }

cd "$COMPOSE_DIR" || die "no compose dir at $COMPOSE_DIR"
[[ -f .env ]] || die "no .env in $COMPOSE_DIR"

# ── 1. Backup FIRST. A deploy that cannot be undone is not a deploy. ─────────
if [[ $DO_BACKUP -eq 1 ]]; then
  log "pre-deploy backup"
  bash "$SCRIPT_DIR/backup.sh" --tag "predeploy" \
    || die "backup FAILED — refusing to deploy. Fix the backup, then retry (or --skip-backup if you accept the risk)."
else
  echo "[warn] backup skipped by flag"
fi

# ── 2. Code ──────────────────────────────────────────────────────────────────
if [[ $DO_PULL -eq 1 ]]; then
  log "pull $BRANCH"
  cd "$APP_ROOT"
  git fetch --prune origin
  git checkout "$BRANCH"
  BEFORE=$(git rev-parse --short HEAD)
  git pull --ff-only origin "$BRANCH"
  AFTER=$(git rev-parse --short HEAD)
  echo "  $BEFORE -> $AFTER"
  if [[ "$BEFORE" != "$AFTER" ]]; then
    echo "  changes:"
    git log --oneline "$BEFORE..$AFTER" | sed 's/^/    /'
    # Alembic migrations and init scripts run against real client data.
    # Surface them so a destructive migration is a conscious decision.
    if git diff --name-only "$BEFORE..$AFTER" | grep -qE 'alembic/versions/|scripts/'; then
      echo
      echo "  !! schema-affecting changes in this deploy:"
      git diff --name-only "$BEFORE..$AFTER" | grep -E 'alembic/versions/|scripts/' | sed 's/^/     /'
      echo "     Review for DROP / ALTER ... DROP COLUMN before continuing."
      read -r -p "     Continue? [y/N] " ok
      [[ "$ok" == "y" || "$ok" == "Y" ]] || die "aborted by operator"
    fi
  fi
  cd "$COMPOSE_DIR"
fi

# Case-sensitive bind-mount sources. On Linux a MISSING source is silently
# created as an empty dir, and alert generation then renders with no templates.
log "verifying bind-mount sources"
for d in TEMPLATES skills DOCS/files; do
  [[ -d "$APP_ROOT/$d" ]] || die "missing $APP_ROOT/$d (case-sensitive on Linux)"
  printf '  ok  %-14s %s\n' "$d" "$(du -sh "$APP_ROOT/$d" | cut -f1)"
done

# ── 3. Build ─────────────────────────────────────────────────────────────────
if [[ $DO_BUILD -eq 1 ]]; then
  log "building images (cold build ~30-40 min)"
  docker compose build
fi

# ── 4. Infrastructure ────────────────────────────────────────────────────────
log "infrastructure tier"
docker compose up -d postgres redis minio ollama

printf '  waiting for postgres'
for _ in $(seq 1 60); do
  if docker compose exec -T postgres pg_isready -U "${POSTGRES_USER:-postgres}" >/dev/null 2>&1; then
    printf ' healthy\n'; break
  fi
  printf '.'; sleep 2
done
docker compose exec -T postgres pg_isready -U "${POSTGRES_USER:-postgres}" >/dev/null 2>&1 \
  || die "postgres never became healthy"

# ── 5. Schema + seed, EXPLICITLY (see the header comment) ────────────────────
log "init chain (alembic + 112 seed scripts, ~10 min)"
docker compose run --rm init 2>&1 | tee "/var/log/ci/init-$(date -u +%Y%m%dT%H%M%SZ).log"
# tee hides init's exit status behind the pipe; PIPESTATUS is the real one.
[[ "${PIPESTATUS[0]}" -eq 0 ]] || die "init chain FAILED — app tier not started. Read the log above."

# ── 6. App tier. --no-deps so nothing re-evaluates the init gate. ────────────
log "app tier"
docker compose up -d --no-deps \
  api celery_worker celery_beat flower freshrss \
  live_worker_interim live_worker_final ollama-pull

# ── 7. Health ────────────────────────────────────────────────────────────────
log "health"
printf '  waiting for api'
OK=0
for _ in $(seq 1 60); do
  if curl -fsS --max-time 5 "$HEALTH_URL" >/dev/null 2>&1; then OK=1; printf ' online\n'; break; fi
  printf '.'; sleep 3
done
[[ $OK -eq 1 ]] || { docker compose logs --tail 80 api; die "api did not become healthy"; }

docker compose ps

# Any service that is restarting is a failed deploy even if /health is 200.
if docker compose ps --format '{{.Service}} {{.State}}' | grep -qi restarting; then
  docker compose ps
  die "one or more services are restarting — investigate before declaring success"
fi

log "deployed: $(cd "$APP_ROOT" && git rev-parse --short HEAD) on $(hostname)"
echo "  full verification:  bash $SCRIPT_DIR/health.sh"

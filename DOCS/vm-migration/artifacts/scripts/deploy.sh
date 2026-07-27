#!/usr/bin/env bash
# deploy.sh — deploy the current main branch to this host.
#
# Replaces the deploy half of Start-Public-Server.ps1 and
# Promote-StagingToProduction.ps1.
#
#   CI_ENV=prod    bash deploy.sh --yes          # production  (/opt/ci-scientists, main, :8000)
#   CI_ENV=staging bash deploy.sh --yes --gate   # staging (/opt/ci-scientists-staging, staging, :8001)
#   CI_ENV=prod    bash deploy.sh                # same, but prompt before schema changes
#
#   Flags:
#     --no-pull       deploy the working tree as-is (no git fetch/checkout/pull)
#     --no-build      skip the image build (config-only change)
#     --no-web        skip the vite build; keep the current dist/ (backend-only change)
#     --skip-backup   DANGEROUS. Only for a first deploy on an empty DB.
#     --gate          run tests/run_scaling_suite.py in-stack before declaring success
#     --no-tag        do not tag this production deploy
#     -y, --yes       accept schema-affecting changes without prompting (CI=1 implies this)
#
#   Rollback is a re-deploy of a known-good tag:
#     BRANCH=prod-20260726T1400Z CI_ENV=prod bash deploy.sh --yes
#
# ENVIRONMENT SELECTION: CI_ENV (prod|staging) chooses /etc/ci/<env>.conf, which
# sets APP_ROOT / BRANCH / HEALTH_URL / EXPECT_PROJECT / BACKUP_DIR / LOG_DIR.
# Both stacks live on ONE host, so the script refuses to run unless the target
# .env's COMPOSE_PROJECT_NAME matches the environment it was asked for.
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

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

log()  { printf '\n\033[1;36m==> %s\033[0m\n' "$*"; }
die()  { printf '\033[1;31m[fail] %s\033[0m\n' "$*" >&2; exit 1; }

# ── environment selection ────────────────────────────────────────────────────
# ONE host now runs BOTH stacks, so which one we are acting on has to be
# explicit and impossible to get wrong. CI_ENV picks /etc/ci/<env>.conf.
#
# THE BUG THIS REPLACES — it could have deployed staging into production:
#   COMPOSE_DIR was computed from APP_ROOT *before* /etc/ci/ci.conf was sourced,
#   and that source used plain assignment, so it clobbered command-line vars.
#   `APP_ROOT=/opt/ci-scientists-staging BRANCH=staging bash deploy.sh` therefore
#   reset APP_ROOT/BRANCH to prod's values at source time while COMPOSE_DIR still
#   pointed at production — i.e. `git checkout staging` + pull + init + up, all
#   inside /opt/ci-scientists. Config is now read FIRST and every default is
#   `: "${VAR:=...}"`, so an explicit env var always wins.
CI_ENV="${CI_ENV:-prod}"
CONF_USED=""
for f in "/etc/ci/${CI_ENV}.conf" /etc/ci/ci.conf; do
  if [[ -f "$f" ]]; then . "$f"; CONF_USED="$f"; break; fi
done

: "${APP_ROOT:=/opt/ci-scientists}"
: "${BRANCH:=main}"
: "${HEALTH_URL:=http://localhost:8000/health}"
: "${EXPECT_PROJECT:=pharma_ci}"
: "${LOG_DIR:=/var/log/ci}"
: "${NODE_IMG:=node:22-slim}"
COMPOSE_DIR="${COMPOSE_DIR:-$APP_ROOT/pharma_ci}"   # AFTER the conf, never before

DO_PULL=1; DO_BUILD=1; DO_BACKUP=1; DO_WEB=1; DO_GATE=0; DO_TAG=1
# GitHub Actions and most CI runners export CI=true.
ASSUME_YES=0; [[ -n "${CI:-}" ]] && ASSUME_YES=1
for a in "$@"; do case "$a" in
  --no-pull)     DO_PULL=0 ;;
  --no-build)    DO_BUILD=0 ;;
  --skip-backup) DO_BACKUP=0 ;;
  --no-web)      DO_WEB=0 ;;   # backend-only change; keep the current dist/
  --gate)        DO_GATE=1 ;;  # run the in-stack regression suite before success
  --no-tag)      DO_TAG=0 ;;
  -y|--yes)      ASSUME_YES=1 ;;
  *) echo "unknown flag: $a" >&2; exit 2 ;;
esac; done

# Both stacks share one docker daemon and 8 vCPU; two concurrent `compose build`
# runs starve each other. The lock is therefore deliberately COARSE — one deploy
# at a time across prod AND staging, not one per environment.
#
# It is no longer in /tmp. /tmp is sticky (drwxrwxrwt), so a lock directory left
# behind by one operator's killed deploy CANNOT be removed by the other one:
# deploys would wedge for everybody until root intervened. /var/lib/ci/locks is
# setgid staging-ops and group-writable, so either operator can clear a stale lock.
LOCK_DIR="${DEPLOY_LOCK_DIR:-/var/lib/ci/locks}"
LOCK="$LOCK_DIR/ci-deploy.lock.d"
mkdir -p "$LOCK_DIR" 2>/dev/null || die "cannot create lock dir $LOCK_DIR"

# Queue instead of failing: a production hotfix should wait behind a staging
# build, not abort and make the operator retry by hand. Capped so it can never
# hang a terminal forever.
lock_wait="${DEPLOY_LOCK_WAIT:-900}"
lock_waited=0
lock_holder() { cat "$LOCK/who" 2>/dev/null || echo '?'; }
while ! mkdir "$LOCK" 2>/dev/null; do
  holder_pid="$(cat "$LOCK/pid" 2>/dev/null || true)"
  # Reclaim a lock whose owner is gone — kill -9, dropped SSH, reboot.
  if [[ -n "$holder_pid" ]] && ! kill -0 "$holder_pid" 2>/dev/null; then
    log "clearing stale deploy lock (pid $holder_pid, $(lock_holder), no longer running)"
    rm -rf "$LOCK" 2>/dev/null \
      || die "stale lock $LOCK is not removable by $(id -un) — have the other operator or root remove it"
    continue
  fi
  if (( lock_waited == 0 )); then
    log "waiting for deploy lock held by $(lock_holder) — up to ${lock_wait}s"
  fi
  (( lock_waited >= lock_wait )) \
    && die "another deploy is in progress ($(lock_holder), pid ${holder_pid:-?}) — waited ${lock_wait}s"
  sleep 5
  lock_waited=$(( lock_waited + 5 ))
done
echo $$ > "$LOCK/pid"
echo "$(id -un) [$CI_ENV] since $(date -u +%FT%TZ)" > "$LOCK/who"
chmod g+w "$LOCK" "$LOCK"/* 2>/dev/null || true
trap 'rm -rf "$LOCK"' EXIT

cd "$COMPOSE_DIR" || die "no compose dir at $COMPOSE_DIR"
[[ -f .env ]] || die "no .env in $COMPOSE_DIR"

# Belt AND braces on top of the conf-ordering fix: prove the directory we are
# standing in really is the environment we were asked for, by reading the one
# value that actually decides which volumes get touched. Mirrors the guard in
# clone-prod-to-local.sh. This is also the mechanism that keeps a staging-only
# operator from reaching production.
PROJ="$(grep -m1 -E '^COMPOSE_PROJECT_NAME=' .env | cut -d= -f2- | tr -d '\r')"
[[ "$PROJ" == "$EXPECT_PROJECT" ]] || die \
  "COMPOSE_PROJECT_NAME in $COMPOSE_DIR/.env is '$PROJ' but CI_ENV=$CI_ENV expects '$EXPECT_PROJECT'. Refusing."

printf '  env=%s  root=%s  branch=%s  project=%s  conf=%s\n' \
  "$CI_ENV" "$APP_ROOT" "$BRANCH" "$PROJ" "${CONF_USED:-<none>}"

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
      # A bare `read` here hangs forever under cron/systemd/CI with no TTY, which
      # looks identical to a slow deploy. Keep the human gate when someone is
      # actually watching; fail loudly rather than silently hanging when not.
      if [[ $ASSUME_YES -eq 1 ]]; then
        echo "     [--yes / CI=1] schema-affecting changes ACCEPTED without prompting."
      elif [[ -t 0 ]]; then
        read -r -p "     Continue? [y/N] " ok
        [[ "$ok" == "y" || "$ok" == "Y" ]] || die "aborted by operator"
      else
        die "schema-affecting changes and no TTY. Re-run with --yes once you have read the diff above."
      fi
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

# ── 2b. Frontend ─────────────────────────────────────────────────────────────
# docker-compose.yml mounts ${WEB_DIST:-../dist} at /app/web, and there is no
# Node on this host and no baked-SPA image — so without this step a deploy ships
# new backend code behind the PREVIOUS release's UI, silently.
#
# Build into dist.new and rsync the CONTENTS into the live dist/:
#   * `mv dist.new dist` swaps the inode; a running container's bind mount stays
#     attached to the orphaned old directory forever.
#   * `vite build` straight into dist/ empties it (emptyOutDir) under live traffic.
# rsync --delete over the same inode is sub-second and needs no api restart,
# because StaticFiles reads from disk per request.
if [[ $DO_WEB -eq 1 ]]; then
  log "frontend build (vite -> dist/)"
  command -v rsync >/dev/null || die "rsync not installed (apt install rsync)"
  mkdir -p "$APP_ROOT/.npm-cache" "$APP_ROOT/dist"
  # -u so npm ci does not leave root-owned node_modules/dist that the NEXT
  # deploy (running as a normal user) then fails on with EACCES.
  docker run --rm \
    -u "$(id -u):$(id -g)" \
    -e HOME=/tmp -e npm_config_cache=/build/.npm-cache \
    -v "$APP_ROOT":/build -w /build \
    "$NODE_IMG" sh -c 'npm ci --no-audit --no-fund && npx vite build --outDir dist.new --emptyOutDir' \
    || die "frontend build FAILED — refusing to ship a backend the UI does not match"
  [[ -s "$APP_ROOT/dist.new/index.html" ]] || die "dist.new/index.html missing after build"
  rsync -a --delete "$APP_ROOT/dist.new/" "$APP_ROOT/dist/"
  rm -rf "$APP_ROOT/dist.new"
  echo "  dist/ updated ($(du -sh "$APP_ROOT/dist" | cut -f1))"
fi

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
mkdir -p "$LOG_DIR"
docker compose run --rm init 2>&1 | tee "$LOG_DIR/init-$(date -u +%Y%m%dT%H%M%SZ).log"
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

# ── 8. Optional regression gate. Use on STAGING before promoting to prod. ────
if [[ $DO_GATE -eq 1 ]]; then
  log "regression gate — tests/run_scaling_suite.py, in-stack"
  docker compose run --rm --no-deps api python tests/run_scaling_suite.py \
    || die "scaling suite FAILED on $CI_ENV — do not promote"
fi

# ── 9. Provenance. A rollback needs a name, not a scroll through git log. ────
SHA="$(cd "$APP_ROOT" && git rev-parse HEAD)"
mkdir -p "$LOG_DIR"; echo "$SHA" > "$LOG_DIR/deployed.sha"
if [[ $DO_TAG -eq 1 && "$CI_ENV" == "prod" ]]; then
  TAG="prod-$(date -u +%Y%m%dT%H%MZ)"
  # Non-fatal: a tag we could not push is not a reason to fail a good deploy.
  if (cd "$APP_ROOT" && git tag -f "$TAG" "$SHA" >/dev/null 2>&1 && git push -q --force origin "$TAG" 2>/dev/null); then
    echo "  tagged $TAG   (rollback: BRANCH=$TAG CI_ENV=prod $0 --yes)"
  else
    echo "  [warn] could not push deploy tag (non-fatal)"
  fi
fi

log "deployed: $(cd "$APP_ROOT" && git rev-parse --short HEAD) on $(hostname) [$CI_ENV]"
echo "  full verification:  CI_ENV=$CI_ENV bash $SCRIPT_DIR/health.sh"

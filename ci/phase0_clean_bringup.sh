#!/usr/bin/env bash
# Phase-0 clean-bring-up gate (scaling plan) — MASTER-SCHEMA.md §4 / part-0 §"Phase-0 acceptance gate".
#
# Proves, on a COMPLETELY FRESH volume, that the whole 39-table Phase-0 schema +
# every FK + the lifecycle/onboarding columns + the keystone index + the
# contract-status view + the staging column + the storable platform-global rows
# come up clean and the chain is re-runnable (idempotent). Required GREEN before P1.
#
# SAFETY: this script runs `docker compose down -v` (DESTROYS the volume). It is
# hard-pinned to an ISOLATED throwaway project (pharmaci_phase0ci) so it can NEVER
# touch the working `pharmaci_staging` stack or production `pharma_ci`. It builds a
# fresh image (so the COPY'd-in scripts are tested — the real deploy path, catching
# any stale-COPY cache), and brings up ONLY postgres+init (never `api`, so it never
# clashes with staging's published 8001).
#
# Usage:   DOCKER=/c/Program\ Files/Docker/Docker/resources/bin/docker.exe bash ci/phase0_clean_bringup.sh
#   (DOCKER defaults to `docker` if on PATH.)
set -uo pipefail

DOCKER="${DOCKER:-docker}"
PROJECT="pharmaci_phase0ci"          # ISOLATED scratch project — never staging/prod
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
COMPOSE="$REPO_ROOT/pharma_ci/docker-compose.yml"
PG="${PROJECT}-postgres-1"
PSQL=(exec -T postgres psql -U postgres -d pharma_ci -v ON_ERROR_STOP=1)

# ---- guardrail: refuse anything that is not the scratch project --------------
case "$PROJECT" in
  pharmaci_staging|pharma_ci|*staging*|*v5*) echo "REFUSING: project '$PROJECT' is not the scratch project"; exit 2;;
esac

dc() { "$DOCKER" compose -p "$PROJECT" -f "$COMPOSE" "$@"; }
fail() { echo; echo "❌ PHASE-0 GATE FAILED: $1"; exit 1; }
step() { echo; echo "── $1 ──"; }

cd "$REPO_ROOT/pharma_ci" || fail "cannot cd to pharma_ci"

step "1/8  Destroy the scratch volume (down -v) — ONLY project $PROJECT"
dc down -v --remove-orphans 2>&1 | tail -3

step "2/8  Build a fresh image (bakes the Phase-0 scripts via COPY — real deploy path)"
dc build init 2>&1 | tail -5 || fail "image build failed"

step "3/8  Bring up a fresh postgres + wait for health"
dc up -d postgres 2>&1 | tail -2 || fail "postgres up failed"
for i in $(seq 1 40); do
  s="$("$DOCKER" inspect -f '{{.State.Health.Status}}' "$PG" 2>/dev/null)"
  [ "$s" = "healthy" ] && break
  sleep 3
done
[ "$s" = "healthy" ] || fail "postgres did not become healthy"

step "4/8  Run the FULL init &&-chain (alembic + base + Phase-0) — must exit 0"
dc run --rm --no-deps init 2>&1 | tail -8
rc="${PIPESTATUS[0]}"
[ "$rc" = "0" ] || fail "init &&-chain exited $rc (UndefinedTable / FK / DuplicateTable?)"
echo "init exit code: 0"

step "5/8  Schema assertions (39 tables, FKs, types, NULL-in-PK, keystone, view, seed)"
dc "${PSQL[@]}" -f - < "$REPO_ROOT/ci/phase0_assertions.sql" || fail "schema assertions failed"

step "6/8  Idempotency — re-run the init chain, must exit 0 (no-op)"
dc run --rm --no-deps init 2>&1 | tail -4
rc2="${PIPESTATUS[0]}"
[ "$rc2" = "0" ] || fail "second init run exited $rc2 (not idempotent)"
echo "second init exit code: 0"
dc "${PSQL[@]}" -tAc "SELECT count(*) FROM therapy_areas;" | grep -qx 3 || fail "therapy_areas row count changed on re-run (not idempotent)"
echo "therapy_areas still exactly 3 rows after re-run (idempotent)"

step "7/8  Importability smoke — fleet_coordinator seam + substrate queryable (§4.11)"
dc run --rm --no-deps init python -c "
import app.fleet_coordinator as fc
from app.database import SessionLocal
assert callable(fc.acquire_planes) and callable(fc.assert_holds_plane), 'seam not importable'
assert set(fc.PLANE_LOCK) >= {'plane1_array','plane2_feeds','plane3_trials'}, 'PLANE_LOCK incomplete'
db = SessionLocal()
from sqlalchemy import text
db.execute(text('SELECT 1 FROM corpus_rewrite_runs LIMIT 1'))
db.execute(text('SELECT 1 FROM backfill_runs LIMIT 1'))
db.close()
print('fleet_coordinator import + corpus_rewrite_runs/backfill_runs queryable: OK')
" 2>&1 | tail -3
[ "${PIPESTATUS[0]}" = "0" ] || fail "importability/queryable smoke failed"

step "8/8  Tear down the scratch stack"
dc down -v --remove-orphans 2>&1 | tail -2

echo
echo "================================================================"
echo "✅ PHASE-0 CLEAN-BRING-UP GATE: PASSED"
echo "   fresh volume → 39 tables + FKs + keystone + view + seed, idempotent"
echo "================================================================"

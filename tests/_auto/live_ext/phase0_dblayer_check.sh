#!/usr/bin/env bash
# Phase 0 (foundation) DB-layer acceptance — DOCS 18 §5 "Phase 0".
# Proves the DDL is valid + idempotent against a THROWAWAY scratch database
# (never the prod schema), the script is wired into the compose init chain, there
# is no FK to the articles hypertable, and the full app still imports with the new
# models + permission + config keys registered. Exits non-zero on any failure.
set -euo pipefail
cd "$(dirname "$0")/../../.."
COMPOSE="pharma_ci/docker-compose.yml"
export MSYS_NO_PATHCONV=1
SRC="/$(pwd)/pharma_ci/app"; SCRIPTS="/$(pwd)/pharma_ci/scripts"

echo "[phase0] static: compose chain wiring + no raw articles FK"
grep -q "python scripts/create_live_event_tables.py &&" "$COMPOSE" || { echo "FAIL: create_live_event_tables.py not wired"; exit 1; }
grep -q "python scripts/seed_live_defaults.py &&" "$COMPOSE" || { echo "FAIL: seed_live_defaults.py not wired"; exit 1; }
# create_live_event_tables must appear AFTER create_event_tables, BEFORE create_orphan_tables
awk '/create_event_tables.py/{a=NR} /create_live_event_tables.py/{b=NR} /create_orphan_tables.py/{c=NR} END{ if(!(a<b && b<c)){print "FAIL: init-chain order wrong ("a","b","c")"; exit 1} }' "$COMPOSE"
if grep -q "REFERENCES articles" pharma_ci/scripts/create_live_event_tables.py; then echo "FAIL: create script references articles"; exit 1; fi
echo "  ok  wiring + ordering + no articles FK"

echo "[phase0] runtime: scratch-DB DDL gate + app registration"
docker compose -f "$COMPOSE" exec -T postgres sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -q -c "DROP DATABASE IF EXISTS live_selftest;" -c "CREATE DATABASE live_selftest;"' >/dev/null 2>&1

set +e
docker compose -f "$COMPOSE" run --rm --no-deps -T \
  -v "${SRC}:/app/app:ro" -v "${SCRIPTS}:/app/scripts:ro" api sh -c '
set -e
export DATABASE_URL="${DATABASE_URL%/*}/live_selftest"
python scripts/create_live_event_tables.py >/dev/null
python scripts/seed_live_defaults.py >/dev/null
python scripts/create_live_event_tables.py >/dev/null   # idempotent re-run
python - <<PYEOF
from sqlalchemy import inspect
from app.database import engine
insp = inspect(engine)
tabs = set(insp.get_table_names())
expected = {"live_events","live_sessions","live_audio_chunks","live_transcript_segments","live_slides","live_markers","live_artifacts","live_ship_log","transcription_configs"}
assert not (expected - tabs), f"MISSING: {expected - tabs}"
for t in ["live_events","live_ship_log"]:
    for fk in insp.get_foreign_keys(t):
        assert fk["referred_table"] != "articles", f"{t} FK to articles!"
assert insp.get_pk_constraint("live_audio_chunks")["constrained_columns"] == ["session_id","seq"]
print("  ok  9 tables, idempotent, composite PK, no articles FK")
PYEOF
python - <<PYEOF
import app.main  # full-app import regression (models/__init__ changed)
from app.permissions import ALL_PERMISSIONS, SECTION_KEYS
from app.config import settings
assert "live.manage" in ALL_PERMISSIONS and "live.ship" in ALL_PERMISSIONS
assert "view.liveevents" in SECTION_KEYS
assert settings.live_asr_engine == "gemini"
assert settings.s3_bucket_live == "pharma-ci-live"
print("  ok  app.main imports; perms + section key + config keys registered")
PYEOF
echo PHASE0_DBLAYER_OK
'
rc=$?
set -e
docker compose -f "$COMPOSE" exec -T postgres sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -q -c "DROP DATABASE IF EXISTS live_selftest;"' >/dev/null 2>&1
[ $rc -eq 0 ] && echo "PHASE0 DB-LAYER: ALL GREEN" || { echo "PHASE0 DB-LAYER: FAILED"; exit 1; }

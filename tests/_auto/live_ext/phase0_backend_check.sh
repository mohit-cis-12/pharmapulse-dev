#!/usr/bin/env bash
# Phase 0 (foundation) BACKEND acceptance — DOCS 18 §5 "Phase 0" (API rows).
# Tier 1: full-app import, /live route registration, Celery live-queue/routes/tasks
#         + per-task time-limits, and pure timezone/catalyst logic (against live DB).
# Tier 2: full TestClient events-CRUD round-trip on a THROWAWAY scratch DB —
#         POST->201 with IST->UTC, catalyst sync, validation 422s, list/get/patch, cancel.
# No prod rebuild; scratch DB is created + dropped. Exits non-zero on any failure.
set -euo pipefail
cd "$(dirname "$0")/../../.."
COMPOSE="pharma_ci/docker-compose.yml"
export MSYS_NO_PATHCONV=1
SRC="/$(pwd)/pharma_ci/app"; WORKERS="/$(pwd)/pharma_ci/workers"

echo "[phase0-backend] Tier 1 — wiring (live DB, mounted code)"
docker compose -f "$COMPOSE" run --rm --no-deps -T -v "${SRC}:/app/app:ro" -v "${WORKERS}:/app/workers:ro" api python - <<'PYEOF'
import app.main
from app.main import app as a
routes = {getattr(r, "path", None) for r in a.routes}
for p in ["/live/events","/live/config","/live/events/{event_id}","/live/events/{event_id}/cancel"]:
    assert p in routes, f"missing {p}"
from workers.celery_app import celery_app
import workers.live_tasks
qnames = {q.name for q in celery_app.conf.task_queues}
assert {"live_interim","live_final"} <= qnames, qnames   # scale rework split the live lane
troutes = celery_app.conf.task_routes
assert troutes["workers.live_tasks.session_transcriber"]["queue"] == "live_interim"
assert troutes["workers.live_tasks.process_event"]["queue"] == "live_final"
for t in ["workers.live_tasks.session_transcriber","workers.live_tasks.process_event","workers.live_tasks.live_calendar_sweep","workers.live_tasks.live_media_janitor"]:
    assert t in celery_app.tasks, t
assert celery_app.conf.task_annotations["workers.live_tasks.process_event"]["time_limit"] == 7500
from app.api.live_events import _local_to_utc, _utc_to_local_iso, _catalyst_type
assert _local_to_utc("2026-07-29T17:00:00","Asia/Kolkata").hour == 11
assert _local_to_utc("2026-07-29T09:00:00","America/New_York").hour == 13
assert _catalyst_type("earnings_call") == "earnings" and _catalyst_type("medical_congress") == "conference"
print("  ok  routes + celery queue/routes/tasks/limits + tz/catalyst logic")
PYEOF

echo "[phase0-backend] Tier 2 — integration (scratch DB, TestClient)"
docker compose -f "$COMPOSE" exec -T postgres sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -q -c "DROP DATABASE IF EXISTS live_selftest;" -c "CREATE DATABASE live_selftest;"' >/dev/null 2>&1
set +e
docker compose -f "$COMPOSE" run --rm --no-deps -T -v "${SRC}:/app/app:ro" -v "${WORKERS}:/app/workers:ro" api sh -c '
export DATABASE_URL="${DATABASE_URL%/*}/live_selftest"
python - <<PYEOF
from app.database import Base, engine, SessionLocal
import app.models
from app.models.therapy_area import TherapyArea
from app.models.intelligence import Catalyst
from app.models.user import User, UserRole
from app.models.live_event import LiveEvent, LiveSession, LiveArtifact, LiveShipLog
from app.models.transcription_config import TranscriptionConfig
from app.security import create_access_token
from sqlalchemy import select
Base.metadata.create_all(engine, tables=[t.__table__ for t in [TherapyArea,User,Catalyst,LiveEvent,LiveSession,LiveArtifact,LiveShipLog,TranscriptionConfig]], checkfirst=True)
with SessionLocal() as db:
    db.add(TherapyArea(key="BC_HRP", label="Breast Cancer (HR+)", enabled=True, is_default=True, position=0, onboarding_status="active", activity_tier="standard"))
    admin = User(email="livetest-admin@example.com", name="LiveTest Admin", role=UserRole.admin, is_active=True, permissions=[])
    db.add(admin); db.commit(); db.refresh(admin); admin_id = str(admin.id)
from fastapi.testclient import TestClient
from app.main import app
client = TestClient(app); H = {"Authorization": f"Bearer {create_access_token(admin_id)}"}
cfg = client.get("/live/config", headers=H).json()
assert "BC_HRP" in {f["key"] for f in cfg["feed_keys"]} and cfg["asr"]["default_engine"] == "gemini"
body = {"title":"AZN Q2 2026 Earnings","company":"AstraZeneca","ticker":"AZN","event_type":"earnings_call","feed_keys":["BC_HRP"],"starts_at_local":"2026-07-29T17:00:00","timezone":"Asia/Kolkata","duration_min":60,"config":{"slide_capture":True}}
r = client.post("/live/events", json=body, headers=H); assert r.status_code == 201, r.text
eid = r.json()["id"]; assert r.json()["starts_at"].startswith("2026-07-29T11:30:00")
with SessionLocal() as db:
    cat = db.execute(select(Catalyst).where(Catalyst.dedup_key == f"live_event:{eid}")).scalar_one_or_none()
    assert cat and cat.catalyst_type == "earnings" and cat.confidence == 1.0
assert client.post("/live/events", json={**body,"event_type":"party"}, headers=H).status_code == 422
assert client.post("/live/events", json={**body,"feed_keys":["NOPE"]}, headers=H).status_code == 422
assert client.post("/live/events", json={**body,"timezone":"Mars/Phobos"}, headers=H).status_code == 422
assert any(i["id"] == eid for i in client.get("/live/events", headers=H).json()["items"])
assert client.get(f"/live/events/{eid}", headers=H).json()["event"]["id"] == eid
assert client.patch(f"/live/events/{eid}", json={"notes":"x"}, headers=H).json()["notes"] == "x"
assert client.post(f"/live/events/{eid}/cancel", headers=H).json()["status"] == "cancelled"
with SessionLocal() as db:
    assert db.execute(select(Catalyst).where(Catalyst.dedup_key == f"live_event:{eid}")).scalar_one().status == "cancelled"
print("  ok  config + create(201/IST->UTC) + catalyst + 422s + list/get/patch + cancel")
print("PHASE0_BACKEND_TIER2_OK")
PYEOF
'
rc=$?
set -e
docker compose -f "$COMPOSE" exec -T postgres sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -q -c "DROP DATABASE IF EXISTS live_selftest;"' >/dev/null 2>&1
[ $rc -eq 0 ] && echo "PHASE0 BACKEND: ALL GREEN" || { echo "PHASE0 BACKEND: FAILED"; exit 1; }

#!/usr/bin/env bash
# Phase 1a (capture) BACKEND acceptance — DOCS 18 §5 "Phase 1" (session API).
# Full session-lifecycle round-trip on a THROWAWAY scratch DB via TestClient:
# Go Live (create+resume), chunk upload (idempotent dup / gap 422 / oversize 413),
# slide capture (server near-dup guard + manual bypass), markers (qa_start singular),
# the 2.5s poll (segments/slides_new/health), authed media proxy, end->processing.
# MinIO mocked, Celery eager, chunk writes to a temp dir. No prod touch.
set -euo pipefail
cd "$(dirname "$0")/../../.."
COMPOSE="pharma_ci/docker-compose.yml"
export MSYS_NO_PATHCONV=1
SRC="/$(pwd)/pharma_ci/app"; WORKERS="/$(pwd)/pharma_ci/workers"; STORAGE="/$(pwd)/pharma_ci/storage"

docker compose -f "$COMPOSE" exec -T postgres sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -q -c "DROP DATABASE IF EXISTS live_selftest;" -c "CREATE DATABASE live_selftest;"' >/dev/null 2>&1
set +e
docker compose -f "$COMPOSE" run --rm --no-deps -T -v "${SRC}:/app/app:ro" -v "${WORKERS}:/app/workers:ro" -v "${STORAGE}:/app/storage:ro" api sh -c '
export DATABASE_URL="${DATABASE_URL%/*}/live_selftest"
python - <<PYEOF
import tempfile, datetime
from app.database import Base, engine, SessionLocal
import app.models
from app.models.therapy_area import TherapyArea
from app.models.user import User, UserRole
from app.models.live_event import LiveEvent, LiveSession, LiveAudioChunk, LiveSlide, LiveMarker, LiveTranscriptSegment, LiveArtifact, LiveShipLog
from app.models.transcription_config import TranscriptionConfig
from app.models.intelligence import Catalyst
from app.security import create_access_token
from app.config import settings
from app.live import media
import workers.live_tasks as _LT
# Session-API test: STUB the async enqueues. session_transcriber is a persistent
# loop (running it eagerly would hang go_live forever) and process_event would flip
# the event to "ready" before the post-/end assertion expects "processing". Both
# tasks are covered by their own gates (phase1b / phase2b); here we test the API.
_LT.session_transcriber.delay = lambda *a, **k: None
_LT.process_event.delay = lambda *a, **k: None
settings.live_media_dir = tempfile.mkdtemp()
_store = {}
media.put_object = lambda key, body, ct: (_store.__setitem__(key, (body, ct)) or key)
media.get_object = lambda key: _store[key]
Base.metadata.create_all(engine, tables=[t.__table__ for t in [TherapyArea,User,Catalyst,LiveEvent,LiveSession,LiveAudioChunk,LiveSlide,LiveMarker,LiveTranscriptSegment,LiveArtifact,LiveShipLog,TranscriptionConfig]], checkfirst=True)
with SessionLocal() as db:
    db.add(TherapyArea(key="BC_HRP", label="BC", enabled=True, is_default=True, position=0, onboarding_status="active", activity_tier="standard"))
    admin = User(email="live-sess@test.local", name="A", role=UserRole.admin, is_active=True, permissions=[])
    db.add(admin); db.commit(); db.refresh(admin); admin_id=str(admin.id)
    ev = LiveEvent(title="AZN Q2", event_type="earnings_call", feed_keys=["BC_HRP"], starts_at=datetime.datetime(2026,7,29,11,30,tzinfo=datetime.timezone.utc), timezone="Asia/Kolkata", status="live", created_by=admin.id)
    db.add(ev); db.commit(); db.refresh(ev); eid=str(ev.id)
from fastapi.testclient import TestClient
from app.main import app
c = TestClient(app); H={"Authorization": f"Bearer {create_access_token(admin_id)}"}
r = c.post(f"/live/events/{eid}/sessions", headers=H); assert r.status_code==201, r.text
sid = r.json()["session_id"]; assert r.json()["next_seq"]==0 and r.json()["asr"]["engine"]=="faster_whisper"
assert c.post(f"/live/events/{eid}/sessions", headers=H).json()["resume"] is True
assert c.post(f"/live/sessions/{sid}/chunks", headers={**H,"X-Seq":"0","X-Client-Ts":"0"}, content=b"\x00"*100).json()=={"accepted":True,"next_seq":1}
assert c.post(f"/live/sessions/{sid}/chunks", headers={**H,"X-Seq":"0"}, content=b"x").json().get("dup") is True
c.post(f"/live/sessions/{sid}/chunks", headers={**H,"X-Seq":"1"}, content=b"y"*50)
assert c.post(f"/live/sessions/{sid}/chunks", headers={**H,"X-Seq":"999"}, content=b"z").status_code==422
assert c.post(f"/live/sessions/{sid}/chunks", headers={**H,"X-Seq":"2"}, content=b"a"*1000001).status_code==413
r = c.post(f"/live/sessions/{sid}/slides", headers=H, files={"image":("s.jpg",b"jpegbytes","image/jpeg")}, data={"ts_ms":1000,"phash":"ffffffffffffffff","trigger":"auto","width":1280,"height":720})
assert r.status_code==201 and r.json()["stored"] is True, r.text
skey = r.json()["slide"]["url"].replace("/live/media/","")
assert c.post(f"/live/sessions/{sid}/slides", headers=H, files={"image":("s2.jpg",b"j2","image/jpeg")}, data={"ts_ms":2000,"phash":"ffffffffffffffff","trigger":"auto"}).json()["reason"]=="near_duplicate"
assert c.post(f"/live/sessions/{sid}/slides", headers=H, files={"image":("s3.jpg",b"j3","image/jpeg")}, data={"ts_ms":3000,"phash":"ffffffffffffffff","trigger":"manual"}).json()["stored"] is True
assert c.post(f"/live/sessions/{sid}/markers", headers=H, json={"kind":"qa_start","ts_ms":5000}).status_code==201
assert c.post(f"/live/sessions/{sid}/markers", headers=H, json={"kind":"qa_start","ts_ms":6000}).json()["moved"] is True
assert c.post(f"/live/sessions/{sid}/markers", headers=H, json={"kind":"bogus","ts_ms":1}).status_code==422
p = c.get(f"/live/sessions/{sid}/segments?after=live:-1&include=slides,health", headers=H).json()
assert p["segments"]==[] and len(p["slides_new"])==2 and p["health"]["last_seq"]==1 and p["health"]["session_status"]=="recording"
assert c.get(f"/live/media/{skey}", headers=H).content==b"jpegbytes"
assert c.get("/live/media/live/00000000-0000-0000-0000-000000000000/x/slides/0.jpg", headers=H).status_code==404
assert c.post(f"/live/sessions/{sid}/end", headers=H, json={"client_stats":{"chunks_sent":2}}).status_code==202
with SessionLocal() as db:
    assert db.get(LiveSession, sid).status=="closed" and db.get(LiveEvent, eid).status=="processing"
assert c.post(f"/live/sessions/{sid}/chunks", headers={**H,"X-Seq":"5"}, content=b"x").status_code==409
print("  ok  Go Live / chunks / slides / markers / poll / media proxy / end")
print("PHASE1A_OK")
PYEOF
'
rc=$?
set -e
docker compose -f "$COMPOSE" exec -T postgres sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -q -c "DROP DATABASE IF EXISTS live_selftest;"' >/dev/null 2>&1
[ $rc -eq 0 ] && echo "PHASE1 CAPTURE (backend): ALL GREEN" || { echo "PHASE1 CAPTURE: FAILED"; exit 1; }

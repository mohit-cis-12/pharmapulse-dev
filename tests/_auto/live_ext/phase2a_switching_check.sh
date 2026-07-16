#!/usr/bin/env bash
# Phase 2a (AUDIO engine switching) acceptance — DOCS 18 §5 "Phase 2: Switching".
# resolve_transcription_engine precedence matrix (force-local congress/embargo/offline,
# explicit override, DB row, env default), _fallback_chain (dedup + terminal
# faster_whisper; force-local is local-only), and the /transcription-settings API on
# a scratch DB: GET (no key leak), PUT persist+resolve, 422/404 validation, RBAC 403,
# POST /test probe. No prod touch.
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
import app.live.transcription as T
# gemini-only mode (default) short-circuits every role to Gemini, no local terminal fallback
assert T.resolve_transcription_engine("primary", event_type="medical_congress", db=None)["engine"]=="gemini"
assert T._fallback_chain({"engine":"gemini","forced_local":False})==["gemini"]
T.settings.live_gemini_only = False   # remaining checks exercise the general (multi-engine) resolver
T._is_online = lambda *a, **k: True
assert T.resolve_transcription_engine("primary", event_type="medical_congress", db=None)["forced_local"] is True
assert T.resolve_transcription_engine("primary", embargo_at="2026-09-01", db=None)["engine"]=="faster_whisper"
T._is_online = lambda *a, **k: False
assert T.resolve_transcription_engine("primary", db=None)["engine"]=="faster_whisper"
T._is_online = lambda *a, **k: True
assert T.resolve_transcription_engine("primary", event_config={"asr_engine":"groq"}, db=None)["engine"]=="groq"
assert T._fallback_chain({"engine":"gemini","fallback_engine":"groq","forced_local":False})==["gemini","groq","faster_whisper"]
assert T._fallback_chain({"engine":"gemini","forced_local":True})==["faster_whisper"]
from app.database import Base, engine, SessionLocal
import app.models
from app.models.transcription_config import TranscriptionConfig
from app.models.user import User, UserRole
from app.security import create_access_token
Base.metadata.create_all(engine, tables=[TranscriptionConfig.__table__, User.__table__], checkfirst=True)
with SessionLocal() as db:
    assert T.resolve_transcription_engine("primary", db=db)["engine"]=="gemini"
    admin = User(email="tc-admin@t", role=UserRole.admin, is_active=True, permissions=[])
    member = User(email="tc-member@t", role=UserRole.member, is_active=True, permissions=[])
    db.add_all([admin, member]); db.commit(); db.refresh(admin); db.refresh(member); aid=str(admin.id); mid=str(member.id)
from fastapi.testclient import TestClient
from app.main import app
c = TestClient(app); A={"Authorization": f"Bearer {create_access_token(aid)}"}; M={"Authorization": f"Bearer {create_access_token(mid)}"}
g = c.get("/transcription-settings", headers=A).json()
assert g["primary"]["engine"]=="gemini" and g["live"]["engine"]=="faster_whisper" and "api_key" not in g["primary"]
r = c.put("/transcription-settings/primary", headers=A, json={"engine":"openai","model":"whisper-1","api_key":"sk-secret"})
assert r.status_code==200 and r.json()["has_api_key"] is True and "api_key" not in r.json()
with SessionLocal() as db:
    assert T.resolve_transcription_engine("primary", db=db)["engine"]=="openai"
assert c.put("/transcription-settings/primary", headers=A, json={"engine":"deepgram","model":"x"}).status_code==422
# The live role now accepts cloud interim engines too (cloud interim scale-out, 17 §12 /
# config.live_interim_cloud_engine), not just faster_whisper; only a truly-unknown engine is 422.
assert c.put("/transcription-settings/live", headers=A, json={"engine":"groq","model":"whisper-large-v3-turbo"}).status_code==200
assert c.put("/transcription-settings/live", headers=A, json={"engine":"deepgram","model":"x"}).status_code==422
assert c.put("/transcription-settings/bogus", headers=A, json={"engine":"gemini","model":"x"}).status_code==404
assert c.put("/transcription-settings/primary", headers=M, json={"engine":"gemini","model":"x"}).status_code==403
assert c.post("/transcription-settings/primary/test", headers=M, json={"engine":"gemini","model":"x"}).status_code==403
t = c.post("/transcription-settings/primary/test", headers=A, json={"engine":"faster_whisper","model":"small.en"}).json()
assert t["engine"]=="faster_whisper" and isinstance(t["ok"], bool)
print("  ok  resolver matrix + fallback chain + /transcription-settings API (RBAC/validation/mask)")
print("PHASE2A_OK")
PYEOF
'
rc=$?
set -e
docker compose -f "$COMPOSE" exec -T postgres sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -q -c "DROP DATABASE IF EXISTS live_selftest;"' >/dev/null 2>&1
[ $rc -eq 0 ] && echo "PHASE2A SWITCHING: ALL GREEN" || { echo "PHASE2A SWITCHING: FAILED"; exit 1; }

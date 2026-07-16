#!/usr/bin/env bash
# Phase 3 (REVIEW loop) acceptance — the human review/ship read+edit API that
# Phase 1-2 left unbuilt (DOCS 05 §4). On a scratch DB with a seeded ready event +
# session + final segments + slides + a draft artifact, drives the FULL loop:
#   GET /artifact (full artifact + transcript + slide media-proxy URLs + versions),
#   GET /processing (state + steps), PATCH /artifact (edits + slide star/hide/caption
#   + RBAC 403 + final->?new_version branch), per-stage regenerate (_regenerate_stage
#   + /process?step 202/403), and artifact_version-honoring finalize/ship (draft->412).
# Enqueue stubbed; no prod touch.
set -euo pipefail
cd "$(dirname "$0")/../../.."
COMPOSE="pharma_ci/docker-compose.yml"
export MSYS_NO_PATHCONV=1
SRC="/$(pwd)/pharma_ci/app"; WORKERS="/$(pwd)/pharma_ci/workers"; STORAGE="/$(pwd)/pharma_ci/storage"

docker compose -f "$COMPOSE" exec -T postgres sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -q -c "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname='"'"'live_selftest'"'"';" -c "DROP DATABASE IF EXISTS live_selftest;" -c "CREATE DATABASE live_selftest;"; psql -U "$POSTGRES_USER" -d live_selftest -q -c "CREATE EXTENSION IF NOT EXISTS vector;"' >/dev/null 2>&1
set +e
docker compose -f "$COMPOSE" run --rm --no-deps -T -v "${SRC}:/app/app:ro" -v "${WORKERS}:/app/workers:ro" -v "${STORAGE}:/app/storage:ro" api sh -c '
export DATABASE_URL="${DATABASE_URL%/*}/live_selftest"
python - <<PYEOF
import datetime
from sqlalchemy import select, text as _sqltext
from app.database import Base, engine, SessionLocal
import app.models
from app.models.therapy_area import TherapyArea
from app.models.user import User, UserRole
from app.models.live_event import LiveEvent, LiveSession, LiveTranscriptSegment, LiveSlide, LiveArtifact
from app.security import create_access_token
# Stub enqueue so /process + ship never leak a Celery task to the RUNNING worker
# (which is bound to the main DB, not this scratch DB).
import workers.enrich_tasks as ET
import workers.live_tasks as LT
class _Stub:
    @staticmethod
    def delay(*a, **k): return None
ET.enrich_article = _Stub(); LT.process_event.delay = _Stub.delay
# Bulletproof reset: DROP SCHEMA works even if a stray one-off container holds an
# idle connection (unlike DROP DATABASE, which needs zero connections and gets
# masked under contention). Guarantees a clean slate regardless of leftover state.
with engine.begin() as _c:
    _c.execute(_sqltext("DROP SCHEMA public CASCADE"))
    _c.execute(_sqltext("CREATE SCHEMA public"))
    _c.execute(_sqltext("CREATE EXTENSION IF NOT EXISTS vector"))
Base.metadata.create_all(engine)
with engine.begin() as _conn:
    _conn.execute(_sqltext("ALTER TABLE article_feeds ADD CONSTRAINT uq_article_feeds_test UNIQUE (article_id, feed_key)"))
now = datetime.datetime(2026,7,29,11,30,tzinfo=datetime.timezone.utc)
with SessionLocal() as db:
    db.add(TherapyArea(key="BC_HRP", label="BC", enabled=True, is_default=True, position=0, onboarding_status="active", activity_tier="standard"))
    admin = User(email="rev-admin@t", role=UserRole.admin, is_active=True, permissions=[])
    member = User(email="rev-member@t", role=UserRole.member, is_active=True, permissions=[])
    db.add_all([admin, member]); db.commit(); db.refresh(admin); db.refresh(member); aid=str(admin.id); mid=str(member.id)
    ev = LiveEvent(title="AZN Q2", company="AstraZeneca", ticker="AZN", event_type="earnings_call", feed_keys=["BC_HRP"], starts_at=now, timezone="Asia/Kolkata", duration_min=60, status="ready")
    db.add(ev); db.flush(); eid=str(ev.id)
    sess = LiveSession(event_id=ev.id, status="done"); db.add(sess); db.flush(); sid=str(sess.id)
    for i,(t,txt) in enumerate([(0,"Welcome to the call."),(5000,"Revenue grew 14%.")]):
        db.add(LiveTranscriptSegment(session_id=sess.id, source="final", idx=i, t0_ms=t, t1_ms=t+4000, text=txt, is_final=True))
    sl = LiveSlide(session_id=sess.id, idx=0, ts_ms=1000, phash="0"*16, image_key="live/"+eid+"/"+sid+"/slides/00000.jpg")
    db.add(sl); db.flush(); slide_id=str(sl.id)
    db.add(LiveArtifact(event_id=ev.id, version=1, status="draft", exec_summary="AZN oncology +14%.",
        sections=[{"id":"s0","title":"Prepared","kind":"prepared","t0_ms":0,"t1_ms":5000,"body_md":"CEO remarks","slide_ids":[]}],
        qa_pairs=[{"idx":0,"asker":"Analyst","asker_firm":"JPM","question":"Enhertu?","answerer":"CEO","answer":"Strong.","verbatim_quote":None,"topics":[],"assets":["Enhertu"],"t0_ms":0}],
        metrics=[{"label":"Revenue","value":"+14%","period":"Q2","comparison":None,"kind":"revenue","quote":"grew 14%","t_ms":5000}],
        highlights=[{"feed_key":"BC_HRP","text":"Enhertu momentum","why":"BC","asset":"Enhertu","t_ms":0,"weight":3}],
        speakers=[{"name":"CEO","role":"exec","org":"AZN"}],
        full_md="# AZN Q2 line", llm_meta={"engine":"faster_whisper","model":"distil-large-v3","summary":{"headline":"AZN Q2 +14%","so_what":"Pressure."},"structure":{"model":"deepseek-chat","ms":1200}}))
    db.commit()
from fastapi.testclient import TestClient
from app.main import app
c = TestClient(app); A={"Authorization": "Bearer "+create_access_token(aid)}; M={"Authorization": "Bearer "+create_access_token(mid)}

# 1. GET /artifact — full read (artifact + transcript + slides + versions)
r = c.get("/live/events/"+eid+"/artifact", headers=A); assert r.status_code==200, r.text
j = r.json()
assert j["artifact"]["version"]==1 and j["artifact"]["status"]=="draft"
assert j["artifact"]["exec_summary"]=="AZN oncology +14%." and len(j["artifact"]["qa_pairs"])==1
assert len(j["transcript"])==2 and j["transcript"][0]["text"]=="Welcome to the call."
assert len(j["slides"])==1 and j["slides"][0]["url"]=="/live/media/live/"+eid+"/"+sid+"/slides/00000.jpg"
assert [v["version"] for v in j["versions"]]==[1]
assert c.get("/live/events/"+eid+"/artifact?version=99", headers=A).status_code==404

# 2. GET /processing
p = c.get("/live/events/"+eid+"/processing", headers=A).json()
assert p["state"]=="ready" and p["overall"]=="done" and p["artifact_version"]==1
assert any(s["name"]=="structure" for s in p["steps"])

# 3. PATCH /artifact — RBAC 403 + draft edits + slide ops
assert c.patch("/live/events/"+eid+"/artifact", headers=M, json={"exec_summary":"x"}).status_code==403
qa = j["artifact"]["qa_pairs"]; qa[0]["answer"]="Very strong, +42%."
r = c.patch("/live/events/"+eid+"/artifact", headers=A, json={"exec_summary":"EDITED SUMMARY","qa_pairs":qa,"slide_ops":[{"id":slide_id,"starred":True,"hidden":True,"caption":"Rev chart"}]})
assert r.status_code==200, r.text
j2 = c.get("/live/events/"+eid+"/artifact", headers=A).json()
assert j2["artifact"]["exec_summary"]=="EDITED SUMMARY" and j2["artifact"]["qa_pairs"][0]["answer"]=="Very strong, +42%."
sl2 = j2["slides"][0]; assert sl2["starred"] and sl2["hidden"] and sl2["caption"]=="Rev chart"

# 4. per-stage regenerate — _regenerate_stage (mocked classify_json) + /process?step
from app.live import structuring
structuring.classify_json = lambda *a, **k: {"qa_pairs":[{"asker":"New","question":"Regenerated?","answerer":"CEO","answer":"Yes","assets":[]}]}
res = LT._regenerate_stage(eid, "qa"); assert res["status"]=="regenerated", res
j3 = c.get("/live/events/"+eid+"/artifact", headers=A).json()
assert j3["artifact"]["qa_pairs"][0]["question"]=="Regenerated?" and j3["artifact"]["llm_meta"].get("regenerated")=="qa"
assert c.post("/live/events/"+eid+"/process?step=metrics", headers=A).status_code==202
assert c.post("/live/events/"+eid+"/process?step=metrics", headers=M).status_code==403

# 5. finalize + immutability + new_version branch
assert c.post("/live/events/"+eid+"/artifact/finalize", headers=A).json()["status"]=="final"
assert c.patch("/live/events/"+eid+"/artifact", headers=A, json={"exec_summary":"y"}).status_code==409
r = c.patch("/live/events/"+eid+"/artifact?new_version=true", headers=A, json={"exec_summary":"V2 DRAFT"})
assert r.status_code==200 and r.json()["version"]==2
assert c.get("/live/events/"+eid+"/artifact?version=latest", headers=A).json()["artifact"]["version"]==2
assert c.get("/live/events/"+eid+"/artifact?version=1", headers=A).json()["artifact"]["status"]=="final"

# 6. artifact_version honored in ship: v2 is draft -> 412; v1 is final -> ships
assert c.post("/live/events/"+eid+"/ship", headers=A, json={"feed_keys":["BC_HRP"],"headline":"AZN Q2","artifact_version":2}).status_code==412
r = c.post("/live/events/"+eid+"/ship", headers=A, json={"feed_keys":["BC_HRP"],"headline":"AZN Q2 shipped","artifact_version":1})
assert r.status_code==201, r.text
print("  ok  GET artifact/processing + PATCH edits/slide-ops/RBAC + regenerate + finalize/new_version + artifact_version ship")
print("PHASE3_REVIEW_OK")
PYEOF
'
rc=$?
set -e
docker compose -f "$COMPOSE" exec -T postgres sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -q -c "DROP DATABASE IF EXISTS live_selftest;"' >/dev/null 2>&1
[ $rc -eq 0 ] && echo "PHASE3 REVIEW: ALL GREEN" || { echo "PHASE3 REVIEW: FAILED"; exit 1; }

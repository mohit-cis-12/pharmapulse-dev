#!/usr/bin/env bash
# Phase 2b (structuring + process_event) acceptance — DOCS 08, 17 §5-6, 18 §5.
# A) run_structuring (mocked classify_json) -> §6 shapes (t_ms/idx/feed_key/why/
#    weight), S9 slide alignment, non-empty full_md.
# B) process_event on a scratch DB, BOTH engine paths (mocked transcribe):
#    - faster_whisper -> S1-S9 -> live_artifacts (§6) + final segments + event ready
#    - gemini one-call -> structured mapping -> live_artifacts + full_md
# No prod touch (mocked transcribe + MinIO; scratch DB).
set -euo pipefail
cd "$(dirname "$0")/../../.."
COMPOSE="pharma_ci/docker-compose.yml"
export MSYS_NO_PATHCONV=1
SRC="/$(pwd)/pharma_ci/app"; WORKERS="/$(pwd)/pharma_ci/workers"; STORAGE="/$(pwd)/pharma_ci/storage"

docker compose -f "$COMPOSE" exec -T postgres sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -q -c "DROP DATABASE IF EXISTS live_selftest;" -c "CREATE DATABASE live_selftest;"' >/dev/null 2>&1
set +e
docker compose -f "$COMPOSE" run --rm --no-deps -T -v "${SRC}:/app/app:ro" -v "${WORKERS}:/app/workers:ro" -v "${STORAGE}:/app/storage:ro" api sh -c '
export DATABASE_URL="${DATABASE_URL%/*}/live_selftest"
python - <<PYEOF 2>/dev/null
import tempfile, datetime
from sqlalchemy import select
from app.database import Base, engine, SessionLocal
import app.models
from app.models.live_event import LiveEvent, LiveSession, LiveAudioChunk, LiveSlide, LiveArtifact, LiveTranscriptSegment
from app.config import settings
from app.live import media, structuring, transcription
import app.live.structuring as S
BIG = {"sections":[{"id":"s0","title":"Prepared remarks","kind":"prepared","t0_ms":0,"t1_ms":5000,"body_md":"CEO strategy."}],
 "speakers":[{"name":"Jane CEO","role":"exec","org":"AZN"}],
 "qa_pairs":[{"asker":"Analyst A","asker_firm":"BofA","question":"Margins?","answerer":"CFO","answer":"Up.","verbatim_quote":"q","topics":["margins"],"assets":["Enhertu"],"t0_ms":6000}],
 "metrics":[{"label":"Oncology rev","value":"$5.2B","period":"Q2","comparison":"+14%","kind":"revenue","quote":"...","t_ms":1000}],
 "highlights":[{"feed_key":"BC_HRP","text":"Enhertu momentum","why":"franchise driver","asset":"Enhertu","t_ms":2000,"weight":5}],
 "headline":"AZN Q2 oncology +14%","exec_summary":"AstraZeneca reported oncology revenue of $5.2B.","so_what":"Pressure on rivals."}
S.classify_json = lambda *a, **k: BIG
p = structuring.run_structuring([{"t0_ms":0,"t1_ms":2000,"text":"revenue grew fourteen percent","speaker":None}], event={"title":"AZN Q2","company":"AstraZeneca","event_type":"earnings_call","when":"29 Jul 2026"}, feed_keys=["BC_HRP"], feed_labels="BC_HRP", slides=[{"id":"sl1","ts_ms":100}])
assert p["qa_pairs"][0]["idx"]==0 and p["qa_pairs"][0]["t0_ms"]==6000
assert p["metrics"][0]["t_ms"]==1000 and p["highlights"][0]["feed_key"]=="BC_HRP" and p["highlights"][0]["weight"]==5
assert p["sections"][0]["slide_ids"]==["sl1"] and p["exec_summary"] and "## Q&A" in p["full_md"]
Base.metadata.create_all(engine, tables=[t.__table__ for t in [LiveEvent,LiveSession,LiveAudioChunk,LiveSlide,LiveArtifact,LiveTranscriptSegment]], checkfirst=True)
settings.live_media_dir = tempfile.mkdtemp(); media.put_object = lambda k,b,c: k
import workers.live_tasks as LT
def seed():
    with SessionLocal() as db:
        ev = LiveEvent(title="AZN Q2", company="AstraZeneca", ticker="AZN", event_type="earnings_call", feed_keys=["BC_HRP"], starts_at=datetime.datetime(2026,7,29,11,30,tzinfo=datetime.timezone.utc), timezone="Asia/Kolkata", status="processing")
        db.add(ev); db.flush(); sess = LiveSession(event_id=ev.id, status="closed", last_seq=0); db.add(sess); db.flush()
        db.add(LiveAudioChunk(session_id=sess.id, seq=0, byte_len=4)); db.add(LiveSlide(session_id=sess.id, idx=0, ts_ms=100, phash="ff", image_key="k"))
        db.commit(); eid=str(ev.id); sid=str(sess.id)
    media.write_chunk(eid, sid, 0, b"webm"); return eid, sid
transcription.resolve_transcription_engine = lambda role, **k: {"engine":"faster_whisper","model":"small.en","forced_local":False}
transcription.transcribe = lambda path, **k: {"segments":[{"t0_ms":0,"t1_ms":2000,"text":"revenue grew fourteen percent","speaker":None}],"structured":None,"engine":"faster_whisper","model":"small.en","tokens_used":0,"cost_usd":0.0,"duration_s":1.0}
eid, sid = seed(); r = LT.process_event.apply(args=(eid,)).get()
assert r["status"]=="ready" and r["engine"]=="faster_whisper"
with SessionLocal() as db:
    assert db.get(LiveEvent, eid).status=="ready"
    art = db.execute(select(LiveArtifact).where(LiveArtifact.event_id==eid)).scalar_one()
    assert art.exec_summary and art.full_md and art.qa_pairs[0]["t0_ms"]==6000 and art.metrics[0]["t_ms"]==1000 and art.highlights[0]["feed_key"]=="BC_HRP"
    assert art.llm_meta["engine"]=="faster_whisper" and art.llm_meta["summary"]["headline"]
    assert len(db.execute(select(LiveTranscriptSegment).where(LiveTranscriptSegment.session_id==sid, LiveTranscriptSegment.source=="final")).scalars().all())==1
transcription.resolve_transcription_engine = lambda role, **k: {"engine":"gemini","model":"gemini-2.5-flash","forced_local":False}
transcription.transcribe = lambda path, **k: {"segments":[{"t0_ms":0,"t1_ms":2000,"text":"seg","speaker":None}],"structured":dict(BIG, transcript=[{"t0_ms":0,"t1_ms":2000,"text":"seg","speaker":"CEO"}]),"engine":"gemini","model":"gemini-2.5-flash","tokens_used":100,"cost_usd":0.3,"duration_s":5.0}
eid2, _ = seed(); r2 = LT.process_event.apply(args=(eid2,)).get()
assert r2["status"]=="ready" and r2["engine"]=="gemini"
with SessionLocal() as db:
    art2 = db.execute(select(LiveArtifact).where(LiveArtifact.event_id==eid2)).scalar_one()
    assert art2.full_md and art2.qa_pairs[0]["idx"]==0 and art2.metrics[0]["t_ms"]==1000 and art2.llm_meta["engine"]=="gemini"
print("  ok  run_structuring §6 + process_event (whisper + gemini) -> live_artifacts + final segments + ready")
print("PHASE2B_OK")
PYEOF
'
rc=$?
set -e
docker compose -f "$COMPOSE" exec -T postgres sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -q -c "DROP DATABASE IF EXISTS live_selftest;"' >/dev/null 2>&1
[ $rc -eq 0 ] && echo "PHASE2B STRUCTURING: ALL GREEN" || { echo "PHASE2B STRUCTURING: FAILED"; exit 1; }

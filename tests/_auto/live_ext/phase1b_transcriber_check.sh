#!/usr/bin/env bash
# Phase 1b transcriber-loop LOGIC — DOCS 07 §2. Fast (mocked ASR, no model load).
# Verifies session_transcriber: concat present chunks -> transcribe -> UPSERT
# source='live' interim segments (idx 0..N) -> mark chunks transcribed -> exit on
# close; and that a re-run REVISES segments in place (no duplicate rows). The real
# faster-whisper install/decode is the separate (heavy) phase1b_asr_check.sh.
# Also asserts the app imports WITHOUT faster-whisper (lazy import) + warm() amber.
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
import importlib.util, tempfile, datetime
from sqlalchemy import select
# lazy-import guard: app + asr load without the wheel; warm() degrades amber
assert importlib.util.find_spec("faster_whisper") is None
import app.main  # noqa
import app.live.asr as asr
ok, detail = asr.warm(model="tiny.en"); assert ok is False and "faster_whisper" in detail.lower()
from app.database import Base, engine, SessionLocal
import app.models
from app.models.live_event import LiveEvent, LiveSession, LiveAudioChunk, LiveTranscriptSegment
from app.models.transcription_config import TranscriptionConfig
from app.config import settings
from app.live import media
settings.live_media_dir = tempfile.mkdtemp()
# This gate tests the LOCAL decode loop specifically (session_transcriber, non-Gemini
# branch); the process-wide default is live_gemini_only=True, which would short-circuit
# straight to _gemini_progressive_loop and skip everything below.
settings.live_gemini_only = False
# transcription_configs is needed by session_transcriber -> resolve_transcription_engine
# (reads the per-role DB row before falling back to the env default).
Base.metadata.create_all(engine, tables=[t.__table__ for t in [LiveEvent, LiveSession, LiveAudioChunk, LiveTranscriptSegment, TranscriptionConfig]], checkfirst=True)
with SessionLocal() as db:
    ev = LiveEvent(title="AZN Q2", company="AstraZeneca", ticker="AZN", event_type="earnings_call", feed_keys=["BC_HRP"], starts_at=datetime.datetime(2026,7,29,11,30,tzinfo=datetime.timezone.utc), timezone="Asia/Kolkata", status="processing")
    db.add(ev); db.flush()
    sess = LiveSession(event_id=ev.id, status="closed", last_seq=1); db.add(sess); db.flush()
    db.add_all([LiveAudioChunk(session_id=sess.id, seq=0, byte_len=5), LiveAudioChunk(session_id=sess.id, seq=1, byte_len=5)])
    db.commit(); eid=str(ev.id); sid=str(sess.id)
media.write_chunk(eid, sid, 0, b"webm0"); media.write_chunk(eid, sid, 1, b"webm1")
asr.transcribe_file = lambda path, **kw: [{"t0_ms":0,"t1_ms":2000,"text":"revenue grew fourteen percent"},{"t0_ms":2000,"t1_ms":4000,"text":"driven by Enhertu"}]
from workers.live_tasks import session_transcriber
assert session_transcriber.apply(args=(sid,)).get()["segments"]==2
with SessionLocal() as db:
    rows = db.execute(select(LiveTranscriptSegment).where(LiveTranscriptSegment.session_id==sid, LiveTranscriptSegment.source=="live").order_by(LiveTranscriptSegment.idx)).scalars().all()
    assert [r.text for r in rows]==["revenue grew fourteen percent","driven by Enhertu"] and [r.idx for r in rows]==[0,1]
    assert all(r.is_final is False for r in rows)
    assert all(c.transcribed for c in db.execute(select(LiveAudioChunk).where(LiveAudioChunk.session_id==sid)).scalars().all())
asr.transcribe_file = lambda path, **kw: [{"t0_ms":0,"t1_ms":2000,"text":"revenue grew fifteen percent"},{"t0_ms":2000,"t1_ms":4000,"text":"driven by Enhertu and Dato"}]
session_transcriber.apply(args=(sid,)).get()
with SessionLocal() as db:
    rows = db.execute(select(LiveTranscriptSegment).where(LiveTranscriptSegment.session_id==sid, LiveTranscriptSegment.source=="live").order_by(LiveTranscriptSegment.idx)).scalars().all()
    assert len(rows)==2 and rows[0].text=="revenue grew fifteen percent"
print("  ok  lazy import + transcriber loop (upsert/mark/exit) + in-place revision")
print("PHASE1B_LOOP_OK")
PYEOF
'
rc=$?
set -e
docker compose -f "$COMPOSE" exec -T postgres sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -q -c "DROP DATABASE IF EXISTS live_selftest;"' >/dev/null 2>&1
[ $rc -eq 0 ] && echo "PHASE1B TRANSCRIBER (logic): GREEN" || { echo "PHASE1B TRANSCRIBER: FAILED"; exit 1; }

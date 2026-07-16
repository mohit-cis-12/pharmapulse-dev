#!/usr/bin/env bash
# Phase 2d (INCREMENTAL delta-decode) acceptance — DOCS 07 §2 / 17 §12; the scale
# optimization that turns the interim pane from O(call) to O(window). Exercises the
# REAL PyAV seek+decode+merge path in workers/live_tasks.py::_incremental_pass with
# ASR mocked (so it needs no model/words): synthesizes a seekable webm/opus, splits
# it into chunk files, seeds a frozen interim prefix, then asserts:
#   * long call + frozen prefix -> returns merged (frozen preserved + tail offset),
#   * short call -> None (whole-decode), no frozen prefix -> None (bootstrap).
# AMBER-skips (exit 0) if PyAV cannot encode opus in this image. Scratch DB; no prod.
# HEAVY / off-peak: run with RUN_HEAVY=1 when prod is quiet (needs the isolated stack).
set -euo pipefail
cd "$(dirname "$0")/../../.."
COMPOSE="pharma_ci/docker-compose.yml"
export MSYS_NO_PATHCONV=1
SRC="/$(pwd)/pharma_ci/app"; WORKERS="/$(pwd)/pharma_ci/workers"

docker compose -f "$COMPOSE" exec -T postgres sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -q -c "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname='"'"'live_selftest'"'"';" -c "DROP DATABASE IF EXISTS live_selftest;" -c "CREATE DATABASE live_selftest;"' >/dev/null 2>&1
set +e
docker compose -f "$COMPOSE" run --rm --no-deps -T -v "${SRC}:/app/app:ro" -v "${WORKERS}:/app/workers:ro" api sh -c '
export DATABASE_URL="${DATABASE_URL%/*}/live_selftest"
python - <<PYEOF
import os, tempfile
from sqlalchemy import text as _t
from app.database import Base, engine, SessionLocal
import app.models
from app.models.live_event import LiveEvent, LiveSession, LiveTranscriptSegment
from app.config import settings

# Make incremental engage on a short synthetic call (fast encode/decode).
settings.live_incremental_transcription = True
settings.live_incremental_window_s = 20
settings.live_incremental_min_call_s = 10

# --- synthesize a seekable webm/opus of ~SECS seconds (silence; ASR is mocked) ---
def encode_webm(path, secs, rate=48000):
    import av, numpy as np
    container = av.open(path, mode="w", format="webm")
    stream = container.add_stream("libopus", rate=rate)
    try:
        stream.layout = "mono"
    except Exception:
        pass
    pts = 0
    step = rate  # 1 s per frame
    for _ in range(secs):
        arr = np.zeros((1, step), dtype=np.int16)
        frame = av.AudioFrame.from_ndarray(arr, format="s16", layout="mono")
        frame.sample_rate = rate; frame.pts = pts; frame.time_base = __import__("fractions").Fraction(1, rate)
        pts += step
        for pkt in stream.encode(frame):
            container.mux(pkt)
    for pkt in stream.encode(None):
        container.mux(pkt)
    container.close()

work = tempfile.mkdtemp()
settings.live_media_dir = work
try:
    big = os.path.join(work, "big.webm")
    encode_webm(big, 40)   # 40 s call
except Exception as e:
    print(f"  amber  PyAV cannot encode opus in this image ({type(e).__name__}: {e}); skipping")
    print("PHASE2D_INCREMENTAL_SKIP")
    raise SystemExit(0)

import workers.live_tasks as LT
from app.live import media, asr

# Mock the ASR so the test needs no model/words — it validates the seek/decode/merge.
asr.transcribe_samples = lambda samples, **k: [{"t0_ms": 0, "t1_ms": 1500, "text": "TAILWINDOW"}]

Base.metadata.create_all(engine, tables=[LiveEvent.__table__, LiveSession.__table__, LiveTranscriptSegment.__table__], checkfirst=True)
import datetime
with SessionLocal() as db:
    ev = LiveEvent(title="Inc", event_type="earnings_call", feed_keys=["BC_HRP"], starts_at=datetime.datetime(2026,7,29,tzinfo=datetime.timezone.utc), timezone="UTC"); db.add(ev); db.flush()
    sess = LiveSession(event_id=ev.id, status="recording"); db.add(sess); db.flush()
    eid, sid = str(ev.id), str(sess.id)
    # frozen interim prefix covering 0..18s (before the 20s window cutoff)
    for i,(t0,t1) in enumerate([(0,6000),(6000,12000),(12000,18000)]):
        db.add(LiveTranscriptSegment(session_id=sess.id, source="live", idx=i, t0_ms=t0, t1_ms=t1, text=f"FROZEN{i}", is_final=False))
    db.commit()

# lay the synthesized webm down as chunk files in the session chunk dir
cdir = media.chunk_dir(eid, sid); cdir.mkdir(parents=True, exist_ok=True)
data = open(big, "rb").read(); n = 8; step = max(1, len(data)//n)
present = []
for i in range(n):
    (cdir / f"{i}.webm").write_bytes(data[i*step:(i+1)*step] if i < n-1 else data[i*step:])
    present.append(i)

kw = dict(db_factory=SessionLocal, cdir=cdir, session_id=sid, present=present, prompt="",
          use_cloud=False, resolved={"engine":"faster_whisper"}, event_type="earnings_call", embargo_at=None, cfg_json={})

# 1. long call + frozen prefix -> merged (frozen preserved + tail appended/offset)
segs = LT._incremental_pass(**kw)
assert segs is not None, "expected merged segments, got None (seek/decode failed on a valid webm)"
texts = [s["text"] for s in segs]
assert "FROZEN0" in texts and "FROZEN2" in texts, f"frozen prefix not preserved: {texts}"
assert "TAILWINDOW" in texts, f"tail window not present: {texts}"
tail = [s for s in segs if s["text"]=="TAILWINDOW"][0]
assert tail["t0_ms"] >= 18000, "tail not offset into the window"
assert all(segs[i]["t0_ms"] <= segs[i+1]["t0_ms"] for i in range(len(segs)-1)), "segments not monotonic"

# 2. short call -> None (whole-decode is cheap enough)
small = os.path.join(work, "small.webm"); encode_webm(small, 8)
sdir = media.chunk_dir(eid, sid+"-s"); sdir.mkdir(parents=True, exist_ok=True)
(sdir / "0.webm").write_bytes(open(small,"rb").read())
assert LT._incremental_pass(**{**kw, "cdir": sdir, "session_id": sid+"-s", "present":[0]}) is None, "short call should fall back to None"

# 3. no frozen prefix -> None (bootstrap via whole-decode)
with SessionLocal() as db:
    s2 = LiveSession(event_id=ev.id, status="recording"); db.add(s2); db.flush(); sid2=str(s2.id)
cdir2 = media.chunk_dir(eid, sid2); cdir2.mkdir(parents=True, exist_ok=True)
for i in range(n):
    (cdir2 / f"{i}.webm").write_bytes(data[i*step:(i+1)*step] if i < n-1 else data[i*step:])
assert LT._incremental_pass(**{**kw, "cdir": cdir2, "session_id": sid2, "present": present}) is None, "no-prefix should fall back to None"

print("  ok  incremental: merged(frozen+tail offset, monotonic); short-call None; no-prefix None")
print("PHASE2D_INCREMENTAL_OK")
PYEOF
'
rc=$?
set -e
docker compose -f "$COMPOSE" exec -T postgres sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -q -c "DROP DATABASE IF EXISTS live_selftest;"' >/dev/null 2>&1
[ $rc -eq 0 ] && echo "PHASE2D INCREMENTAL: ALL GREEN (or AMBER-skipped)" || { echo "PHASE2D INCREMENTAL: FAILED"; exit 1; }

"""Isolated validation of the progressive/windowed Gemini path + vocabulary.
Runs inside a one-off api container (mounts working tree + _gemini_test.wav).
Exercises: ffmpeg availability, ffprobe duration, real audio cut, the
deterministic _merge_windows dedup/offset logic, and a REAL 2-window
windowed Gemini transcription with the per-event vocabulary prompt."""
import json
import os
import sys

from app.config import settings
from app.live import transcription as T

FAILS = []


def check(name, cond, extra=""):
    print(f"[{'PASS' if cond else 'FAIL'}] {name}{(' — ' + extra) if extra else ''}")
    if not cond:
        FAILS.append(name)


WAV = os.environ.get("TEST_WAV", "/app/_gemini_test.wav")

# ── 1. ffmpeg / ffprobe present in the image ───────────────────────────────
check("ffmpeg+ffprobe available", T._ffmpeg_available())

# ── 2. ffprobe duration (must be >120s so windowing produces ≥2 windows) ────
dur = T._audio_duration_s(WAV)
check("ffprobe duration > 120s (2-window regime)", dur > 120, f"{dur:.1f}s")

# ── 3. real audio cut via ffmpeg libopus ───────────────────────────────────
win_path = None
try:
    win_path = T._cut_audio_window(WAV, 0.0, min(30.0, dur))
    sz = os.path.getsize(win_path)
    check("ffmpeg cut produced a non-trivial .webm window", sz > 2000, f"{sz} bytes")
finally:
    if win_path and os.path.exists(win_path):
        os.unlink(win_path)

# ── 4. vocabulary prompt injection ─────────────────────────────────────────
vocab = "datopotamab deruxtecan\ncamizestrant\ncapivasertib\nTrodelvy\nEnhertu\nTagrisso\nImfinzi\nDESTINY-Breast09\nSERENA-6\nCAPItello"
vp = T.prompt_with_vocab(vocab)
check("vocab prompt contains terms + guardrail clause",
      "datopotamab deruxtecan" in vp and "DESTINY-Breast09" in vp and "EXPECTED TERMS" in vp)
check("empty vocab → '' (falls back to default prompt)", T.prompt_with_vocab("   ") == "")

# ── 5. _merge_windows: offset + dedup logic (deterministic) ────────────────
parts = [
    (0, {"transcript": [{"t0_ms": 0, "t1_ms": 5000, "text": "Revenue grew fourteen percent"}],
         "qa_pairs": [], "metrics": [{"label": "Revenue", "value": "+14%", "t_ms": 1000}],
         "sections": [], "highlights": [], "speakers": [{"name": "CEO"}], "exec_summary": ""}),
    (120000, {"transcript": [{"t0_ms": 2000, "t1_ms": 7000, "text": "First question from J P Morgan"}],
              "qa_pairs": [{"question": "Datopotamab launch trajectory?", "answer": "Ahead of plan", "t0_ms": 3000}],
              "metrics": [{"label": "Revenue", "value": "+14%", "t_ms": 500}],  # dup of window 1 → drop
              "sections": [], "highlights": [], "speakers": [{"name": "CEO"}], "exec_summary": ""}),
]
m = T._merge_windows(parts)
check("merge: transcript from both windows", len(m["transcript"]) == 2, f"{len(m['transcript'])} segs")
check("merge: window-2 timestamp offset applied (+120000ms)",
      any(s["t0_ms"] == 122000 for s in m["transcript"]))
check("merge: duplicate metric deduped across seam", len(m["metrics"]) == 1, f"{len(m['metrics'])} metrics")
check("merge: duplicate speaker deduped", len(m["speakers"]) == 1, f"{len(m['speakers'])} speakers")
check("merge: qa carried + re-indexed", len(m["qa_pairs"]) == 1 and m["qa_pairs"][0].get("idx") == 0)
check("merge: exec_summary left blank for S7 recompute", m["exec_summary"] == "")

# ── 6. REAL windowed Gemini end-to-end (2 windows) + vocab ─────────────────
# Force the windowed branch: threshold below the clip length. window_s floors
# at 120 internally, so a ~200s clip → 2 overlapping windows → real merge.
settings.live_gemini_window_threshold_s = 60
settings.live_gemini_window_s = 120
settings.live_gemini_overlap_s = 30

eng = T.GeminiEngine({"model": T.ENGINE_DEFAULT_MODEL["gemini"]}, api_key=os.environ.get("GEMINI_API_KEY"))
avail, why = eng.is_available()
check("Gemini engine available (key present)", avail, why)

res = eng.transcribe_file(WAV, prompt=vp, want_structured=True)
st = res.get("structured") or {}
segs = res.get("segments") or []
blob = (json.dumps(st) + " " + " ".join(s.get("text", "") for s in segs)).lower()

print(f"    → segments={len(segs)} qa={len(st.get('qa_pairs', []))} "
      f"metrics={len(st.get('metrics', []))} highlights={len(st.get('highlights', []))} "
      f"speakers={len(st.get('speakers', []))} elapsed={res.get('duration_s')}s")

check("windowed: produced transcript segments", len(segs) > 0, f"{len(segs)} segs")
# Coverage: financials live ONLY in window 1, Q&A ONLY in window 2 → both present
# ⇒ the merge stitched the whole call, not just one window.
check("COVERAGE window-1 (financials: 14% / 12.5bn)",
      "fourteen" in blob or "14" in blob or "12.5" in blob or "twelve point five" in blob)
check("COVERAGE window-2 (Q&A: Morgan / analyst questions)",
      "morgan" in blob or len(st.get("qa_pairs", [])) >= 1)
check("windowed: extracted ≥1 Q&A pair", len(st.get("qa_pairs", [])) >= 1)
# Vocabulary: the tricky assets must be spelled correctly (not phonetic mangles)
check("VOCAB datopotamab deruxtecan spelled correctly", "datopotamab" in blob)
check("VOCAB camizestrant spelled correctly", "camizestrant" in blob)
check("VOCAB Trodelvy / Enhertu present", "trodelvy" in blob or "enhertu" in blob)
check("VOCAB DESTINY-Breast trial named", "destiny" in blob)

# ── 7. single-call path on a real .webm (prod's assembled-chunk format) ────
# Force the single-call branch (huge threshold) and feed a .webm → the code must
# transcode to WAV before upload, else Gemini fails it as video.
import subprocess
import tempfile as _tf

fd, webm = _tf.mkstemp(suffix=".webm")
os.close(fd)
subprocess.run(["ffmpeg", "-v", "error", "-y", "-t", "45", "-i", WAV, "-vn",
                "-c:a", "libopus", "-b:a", "32k", webm], check=True, timeout=120)
settings.live_gemini_window_threshold_s = 100000  # force single whole-file call
res2 = eng.transcribe_file(webm, prompt=vp, want_structured=True)
os.unlink(webm)
st2 = res2.get("structured") or {}
blob2 = json.dumps(st2).lower()
print(f"    → single-call/.webm: segments={len(res2.get('segments') or [])} "
      f"transcript_items={len(st2.get('transcript', []))} elapsed={res2.get('duration_s')}s")
check("single-call on .webm transcoded→WAV and produced structure",
      bool(st2.get("transcript")) or len(res2.get("segments") or []) > 0)
check("single-call/.webm coverage (financials present)",
      "fourteen" in blob2 or "12.5" in blob2 or "twelve point five" in blob2 or "enhertu" in blob2)

print()
if FAILS:
    print(f"RESULT: {len(FAILS)} FAILED → {FAILS}")
    sys.exit(1)
print("RESULT: ALL WINDOWED-GEMINI + VOCAB CHECKS PASSED")

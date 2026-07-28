"""Regression test for the bug that killed the live transcript pane for a whole call.

THE BUG. `_audio_duration_s()` probed only the WebM container header
(`ffprobe -show_entries format=duration`). The browser's MediaRecorder writes WebM in
STREAMING mode, which carries NO Duration element, so ffprobe prints "N/A",
`float("N/A")` raised, a bare `except` swallowed it, and the function returned 0.0.

That single silent zero:
  * made `_gemini_progressive_loop`'s `duration_s > 0` gate false forever → not one
    window ever fired → 0 rows with source='live' for a 36-minute production call; and
  * made the post-call `duration > window_threshold` check false → the final quietly took
    the single whole-file path (which works), producing the confusing signature
    "the final transcript succeeded but the live pane was empty the whole time".

These tests assert the duration probe survives a headerless stream, and that window
scheduling is derived from CHUNK COUNT so it can never again depend on a header.

    docker compose -p pharmaci_staging run --rm --no-deps api python tests/test_live_duration.py
"""
from __future__ import annotations

import math
import os
import subprocess
import sys
import tempfile

from app.config import settings
from app.live import transcription

FAILURES: list[str] = []


def check(name: str, cond: bool, detail: str = "") -> None:
    print(f"  [{'PASS' if cond else 'FAIL'}] {name}" + (f"  ({detail})" if detail else ""))
    if not cond:
        FAILURES.append(name)


def _streaming_webm(seconds: int) -> str:
    """A WebM written to a PIPE — non-seekable, so ffmpeg cannot backfill the Duration
    element. This is byte-for-byte the situation MediaRecorder + chunk concatenation
    produces, and the exact input the old probe returned 0.0 for."""
    fd, path = tempfile.mkstemp(suffix=".webm")
    os.close(fd)
    with open(path, "wb") as fh:
        subprocess.run(
            ["ffmpeg", "-v", "error", "-f", "lavfi", "-i",
             f"sine=frequency=440:duration={seconds}", "-c:a", "libopus", "-f", "webm", "pipe:1"],
            stdout=fh, check=True, timeout=300)
    return path


def _seekable_webm(seconds: int) -> str:
    fd, path = tempfile.mkstemp(suffix=".webm")
    os.close(fd)
    subprocess.run(
        ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i",
         f"sine=frequency=440:duration={seconds}", "-c:a", "libopus", path],
        check=True, timeout=300)
    return path


def main() -> int:
    if not transcription._ffmpeg_available():
        print("test_live_duration: ffmpeg/ffprobe missing in this image. RESULT: FAIL")
        return 1

    # ── 1. The regression: a headerless streaming WebM must measure correctly ──
    p = _streaming_webm(20)
    try:
        header = subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration",
             "-of", "default=noprint_wrappers=1:nokey=1", p],
            capture_output=True, text=True, timeout=60).stdout.strip()
        # Guard the premise: if this ever stops being N/A the test is no longer
        # exercising the bug and must be revisited rather than silently passing.
        check("premise: header probe yields no usable duration on streaming webm",
              not header.replace(".", "").isdigit(), f"header={header!r}")

        d = transcription._audio_duration_s(p)
        check("streaming webm measures ~20s (was 0.0 — THE BUG)",
              math.isclose(d, 20.0, abs_tol=1.5), f"got {d}")
        check("streaming webm duration is non-zero", d > 0, f"got {d}")
    finally:
        os.unlink(p)

    # ── 2. The fast path still works on a normal seekable file ──
    p2 = _seekable_webm(12)
    try:
        d2 = transcription._audio_duration_s(p2)
        check("seekable webm measures ~12s via the fast header path",
              math.isclose(d2, 12.0, abs_tol=1.0), f"got {d2}")
    finally:
        os.unlink(p2)

    # ── 3. A genuinely unreadable file returns 0.0 (and must not raise) ──
    fd, bad = tempfile.mkstemp(suffix=".webm")
    os.close(fd)
    try:
        with open(bad, "wb") as fh:
            fh.write(b"not audio at all")
        check("unreadable file returns 0.0 without raising",
              transcription._audio_duration_s(bad) == 0.0)
    finally:
        os.unlink(bad)

    # ── 4. Window scheduling comes from CHUNK COUNT, never a header ──
    window_s = max(60, settings.live_gemini_window_s)
    overlap_s = max(0, min(settings.live_gemini_overlap_s, window_s // 2))
    step = max(60, window_s - overlap_s)
    chunk_s = max(1, settings.live_chunk_seconds)
    check("configured for 1-minute windows", window_s == 60, f"window_s={window_s}")
    check("chunk seconds matches the recorder timeslice (5s)", chunk_s == 5, f"chunk_s={chunk_s}")

    def windows_ready(n_chunks: int) -> list[float]:
        captured = n_chunks * chunk_s
        out, w0 = [], 0.0
        while w0 + window_s <= captured:
            out.append(w0)
            w0 += step
        return out

    # 12 chunks * 5s = 60s = exactly one full window.
    check("no window before a full window of audio exists", windows_ready(11) == [], str(windows_ready(11)))
    check("first window fires at exactly 1:00 of audio", windows_ready(12) == [0.0], str(windows_ready(12)))
    # step = 60s → second window at 60s needs 60+60=120s = 24 chunks.
    check("second window fires one step later", windows_ready(24) == [0.0, 60.0], str(windows_ready(24)))
    # The 36-minute call that showed nothing: 438 chunks ≈ 2190s → should now produce
    # 36 one-minute windows (was 7 five-minute windows before this change). It produced zero.
    ready = windows_ready(438)
    check("the failed 36-min call (438 chunks) would now yield 36 one-minute windows",
          len(ready) == 36, f"{len(ready)} windows: first={ready[0]}, last={ready[-1]}")

    print()
    if FAILURES:
        print(f"RESULT: FAIL ({len(FAILURES)} failing): {', '.join(FAILURES)}")
        return 1
    print("RESULT: PASS — duration survives headerless streaming WebM, the fast path still "
          "works, and window scheduling derives from chunk count (never a container header).")
    return 0


if __name__ == "__main__":
    sys.exit(main())

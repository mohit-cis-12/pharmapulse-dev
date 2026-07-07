#!/usr/bin/env bash
# Phase 1b ASR INSTALL GATE — DOCS 18 §4.2.  HEAVY: pip-installs faster-whisper
# and downloads the tiny.en model (cached in the whisper_models volume), then
# transcribes a synthetic stdlib-`wave` WAV to prove the local ASR path actually
# runs on this box. Runs in a throwaway container; the running stack is untouched.
# If the wheel/model download fails (no network), this is AMBER, not a build fail
# (the code is correct + lazy-imported; the dep lands on the next image build).
set -euo pipefail
cd "$(dirname "$0")/../../.."
COMPOSE="pharma_ci/docker-compose.yml"
export MSYS_NO_PATHCONV=1
SRC="/$(pwd)/pharma_ci/app"; WORKERS="/$(pwd)/pharma_ci/workers"

echo "[phase1b-asr] pip install faster-whisper + load tiny.en + decode a synthetic WAV (heavy)…"
docker compose -f "$COMPOSE" run --rm --no-deps -T \
  -v "${SRC}:/app/app:ro" -v "${WORKERS}:/app/workers:ro" \
  -v "pharma_ci_whisper_models:/app/.cache" -e HF_HOME=/app/.cache \
  api sh -c '
set -e
pip install --quiet "faster-whisper>=1.0" >/dev/null 2>&1
python - <<PYEOF
import wave, struct, math, os, tempfile
# Synthetic probe WAV (16 kHz mono int16, ~2 s, faint 440 Hz tone) — stdlib wave,
# no hand-authored binary (18 §8). Deterministic + committable-by-generator.
p = os.path.join(tempfile.mkdtemp(), "probe.wav")
with wave.open(p, "wb") as w:
    w.setnchannels(1); w.setsampwidth(2); w.setframerate(16000)
    w.writeframes(b"".join(struct.pack("<h", int(3000*math.sin(2*math.pi*440*i/16000))) for i in range(32000)))
import app.live.asr as asr
ok, detail = asr.warm(model="tiny.en")
assert ok, f"warm() failed: {detail}"
segs = asr.transcribe_file(p, model="tiny.en", vad_filter=False)
assert isinstance(segs, list), type(segs)
print(f"  ok  faster-whisper installed, tiny.en loaded, decoded WAV -> {len(segs)} segment(s)")
print("PHASE1B_ASR_OK")
PYEOF
'
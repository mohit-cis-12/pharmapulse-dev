# CI Scientists Live — off-peak validation runbook

**Why off-peak.** This box's Docker runs in a WSL2 VM capped at **~7.8 GB** (not the host's
15.7 GB). Production (`pharma_ci`, 11 containers) alone uses ~4 GB. The isolated test stack
(`pharmaci_live`) plus the throwaway one-off gate containers push the VM over its limit, which
**slows production**. So the resource-heavy validation below is run only when prod is quiet, and
the isolated stack is **stopped again afterwards**.

The code is complete and the light gates are green (built with the isolated stack up briefly, then
stopped). This runbook is the remaining heavy validation: the full gate suite, the browser (UI)
gates, the incremental delta-decode validation, and the concurrent-scale load test.

## 0. Preconditions
- Production quiet (low traffic). Optionally stop the `staging` stack too: `cd ../pharmapulse-ci-staging/pharma_ci && docker compose down`.
- Work from the isolated worktree: `c:\Dikshant\Platform\pharmapulse-ci-live`.

## 1. Bring the isolated stack up (already built; just start)
```bash
cd "c:/Dikshant/Platform/pharmapulse-ci-live/pharma_ci"
docker compose up -d                      # project pharmaci_live, ports 8002/6381/9020/9021/5557/8083
curl -s -o /dev/null -w "%{http_code}\n" http://127.0.0.1:8002/health   # expect 200
```

## 2. Full backend gate suite (expect ALL GREEN)
```bash
SKIP_UI=1 bash tests/_auto/live_ext/run_all.sh
```
Gates: phase0t, phase0_dblayer, phase0_backend, phase1_capture, phase1b_transcriber, phase2a_switching,
phase2b_structuring, phase2c_ship, phase2c_render, **phase3_review** (the review/ship loop).
If a gate FAILs with `Cannot allocate memory` / container `unexpected EOF`, prod is too busy —
retry when quieter (it is resource pressure, not a code failure).

## 3. Browser (UI) gates — real Chromium, mocked backend
```bash
bash tests/_auto/live_ext/phase0_frontend_check.sh      # calendar/event CRUD
bash tests/_auto/live_ext/phase1c_studio_check.sh       # Studio capture (fabricated stream)
bash tests/_auto/live_ext/phase3_review_ui_check.sh      # NEW: review → edit → finalize → ship
```

## 4. Concurrent-scale check (the 4-5 local-call target)
```bash
bash tests/_auto/live_ext/phase_scale_check.sh          # decode-gate bound, admission caps, force-local, split lanes
```
Then a real dual/quad soak (optional, most representative): open the Studio in 2-4 browser tabs
against `:8002`, Go Live on 4-5 events, and watch `live_worker_interim` RSS + lag stay bounded
(`docker stats pharmaci_live-live_worker_interim-1`). Realistic ceiling ≈ 4-5 LOCAL; add a
`GROQ_API_KEY` to scale interim panes out to cloud.

## 5. Incremental delta-decode — validate, then flip the flag
`live_incremental_transcription` is **OFF** by default (whole-decode; correct but O(call) per cycle).
`_incremental_pass` (workers/live_tasks.py) re-ASRs only the last `live_incremental_window_s` and reuses
the frozen prefix — O(window). It fails safe to whole-decode on any error.

**5a. Automated machinery check** (seek + decode + merge + fallbacks, ASR mocked):
```bash
RUN_HEAVY=1 bash tests/_auto/live_ext/run_all.sh        # adds phase1b_asr + phase2d_incremental
# or just: bash tests/_auto/live_ext/phase2d_incremental_check.sh
```
phase2d asserts: long-call+prefix → merged (frozen preserved + tail offset, monotonic); short-call → None;
no-prefix → None. AMBER-skips if PyAV can't encode opus in the image.

**5b. Real-chunk accuracy spot-check** (the one thing synthetic audio can't fully prove — PyAV seek on
*MediaRecorder* WebM). Capture a >150 s Studio session against `:8002` (real MediaRecorder chunks land in
`live_media/{event}/{session}/chunks`), then compare whole-decode vs incremental for that session:
```bash
docker compose exec -T live_worker_interim python - <<'PY'
from app.database import SessionLocal
from app.models.live_event import LiveSession
from workers.live_tasks import _incremental_pass, _interim_local_kwargs
from app.live import media, asr
from app.config import settings
settings.live_incremental_transcription = True
sid = "<SESSION_ID_FROM_THE_CAPTURE>"
with SessionLocal() as db:
    s = db.get(LiveSession, sid); eid = str(s.event_id)
cdir = media.chunk_dir(eid, sid)
present = sorted(int(p.stem) for p in cdir.glob("*.webm"))
# whole-decode baseline
whole = asr.transcribe_file(str(next(cdir.glob("*.webm"))), **_interim_local_kwargs())  # (concat in practice)
inc = _incremental_pass(db_factory=SessionLocal, cdir=cdir, session_id=sid, present=present,
                        prompt="", use_cloud=False, resolved={"engine":"faster_whisper"},
                        event_type="earnings_call", embargo_at=None, cfg_json={})
print("incremental segments:", None if inc is None else len(inc))
# Eyeball: the incremental TAIL text should match the whole-decode tail with no gap/dup at the window seam.
PY
```
If the tail matches with no boundary gap/dup, enable it: set `LIVE_INCREMENTAL_TRANSCRIPTION=true`
in `pharma_ci/.env` and `docker compose up -d --force-recreate live_worker_interim`. If seek is
inaccurate, leave it OFF — the decode-gate + admission caps still bound the box at 4-5 concurrent
(just with higher interim lag on long calls); the FINAL transcript is unaffected either way.

## 5c. Gemini whole-file windowing + vocabulary (REAL key, keyed cutover gate)

The FAST suite runs keyless, so it does **not** exercise the production Gemini path. This gate does —
it needs a real `GEMINI_API_KEY` (already in `pharma_ci/.env`) and a >120 s spoken-audio WAV. It
proved out two prod-critical fixes (both would have failed the FIRST real live call):
- **Files API ACTIVE-wait** — an uploaded audio file is `PROCESSING` before `generate_content` may
  use it (`_wait_files_active`); using it immediately is `400 FAILED_PRECONDITION`.
- **WAV, not .webm** — Gemini infers `video/webm` from the extension and fails an audio-only webm as
  video. Windows are cut to 16 kHz mono WAV (`_cut_audio_window`), and the single whole-file call
  transcodes any non-safe container to WAV first (`_transcode_to_wav`) — this is what prod's
  assembled-chunk `.webm` hits.

```bash
# Generate a >120s spoken WAV (any TTS; on Windows: System.Speech → _gemini_test.wav), then:
cd "c:/Dikshant/Platform/pharmapulse-ci-live/pharma_ci"
MSYS_NO_PATHCONV=1 docker compose run --rm --no-deps -T \
  -v "$(pwd -W):/mnt/wt:ro" -e TEST_WAV=/mnt/wt/_gemini_test.wav \
  api python /mnt/wt/../tests/_auto/live_ext/phase_gemini_windowed_check.py
```
Asserts: ffmpeg cut, `_merge_windows` offset+dedup, a real 2-window transcription that covers BOTH
window-1 (financials) and window-2 (Q&A) — proving the merge stitched the whole call — the per-event
vocabulary terms transcribed exactly, and the single-call `.webm`→WAV path. Expect
`RESULT: ALL WINDOWED-GEMINI + VOCAB CHECKS PASSED`.

## 6. Tear down (free the VM for prod)
```bash
cd "c:/Dikshant/Platform/pharmapulse-ci-live/pharma_ci"
docker compose stop          # preserves containers + volumes; restart later with `up -d`
docker ps --filter name=pharmaci_live- -q | wc -l   # expect 0 running
```
Never `docker compose down -v` (would wipe the isolated volumes).

## Human gate (unchanged, DOCS 18 §3)
The one thing no test can fake: **one real live earnings call captured in production**, confirmed
end-to-end (feed item + `.docx`). That happens at Phase 5 cutover after a `GEMINI_API_KEY` is set.

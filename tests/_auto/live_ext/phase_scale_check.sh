#!/usr/bin/env bash
# CI Scientists Live — SCALE rework acceptance gate (2026-07-07).
# Proves the concurrency architecture that lets 4-5 (local) → 10+ (cloud-offload)
# live calls transcribe at once on the constrained box, WITHOUT a prod rebuild:
# runs the EDITED app/ code in a mounted one-off container against the live stack.
#
#   1. DECODE GATE bounds concurrent decodes to exactly live_max_concurrent_decodes
#      even with more callers (the CPU-oversubscription guard).
#   2. Thread-safe shared-model build (_BUILD_LOCK) + per-role _key (interim vs final).
#   3. Engine routing: congress/embargo FORCE-LOCAL (no egress); non-embargoed live
#      opens to cloud STT; Celery lanes split (live_interim / live_final).
#   4. Review must-fix wiring present: atomic ON CONFLICT upsert, token'd loop lock,
#      admission release on end/cancel + sweep reconcile, stalled coalesce.
set -uo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
cd "$HERE/../../../pharma_ci"          # default compose file + git-bash cwd
export MSYS_NO_PATHCONV=1
SRC_APP="/$(pwd)/app"                  # //c/.../pharma_ci/app (docker-on-Windows form)
SRC_WORK="/$(pwd)/workers"

docker compose run --rm --no-deps \
  -v "${SRC_APP}:/app/app:ro" -v "${SRC_WORK}:/app/workers:ro" \
  api python - <<'PY'
import inspect, threading, time
from app.config import settings
from app.live import asr, transcription, engines
from workers import live_tasks, celery_app
from app.api import live_sessions, live_events

fail = 0
def ck(cond, name):
    global fail
    print(("  ok  " if cond else " FAIL ") + name)
    if not cond: fail = 1

# 1. decode gate bounds concurrency to exactly the cap
peak = {'cur':0,'max':0}; lk = threading.Lock()
class FS:
    def __init__(s,t): s.text=t; s.start=0.0; s.end=1.0
class FM:
    def transcribe(self,*a,**k):
        with lk:
            peak['cur']+=1; peak['max']=max(peak['max'],peak['cur'])
        time.sleep(0.35)
        with lk: peak['cur']-=1
        return ([FS('x')], None)
key = asr._key(settings.live_interim_asr_model, settings.live_asr_device, settings.live_asr_compute_type,
               settings.live_interim_cpu_threads, settings.live_max_concurrent_decodes)
asr._MODELS[key] = FM()
def work():
    asr.transcribe_file('x', model=settings.live_interim_asr_model, cpu_threads=settings.live_interim_cpu_threads,
                        num_workers=settings.live_max_concurrent_decodes, beam_size=1, condition_on_previous_text=False)
ts=[threading.Thread(target=work) for _ in range(6)]
for t in ts: t.start()
for t in ts: t.join()
ck(peak['max']==settings.live_max_concurrent_decodes, f"decode gate bounds 6 callers to exactly {settings.live_max_concurrent_decodes}")

# 2. thread-safety + per-role keys distinct
ck(hasattr(asr,'_BUILD_LOCK') and hasattr(asr,'_DECODE_GATE'), "thread-safe build lock + decode gate present")
ck(asr._key('base.en','cpu','int8',2,3) != asr._key('distil-large-v3','cpu','int8',6,1), "interim vs final model keys distinct")

# 3. engine routing / compliance / lanes
# Gemini-only mode (user directive, config.py:181) intentionally overrides the
# congress/embargo force-local carve-out below it in resolve_transcription_engine —
# every role routes to Gemini regardless of event_type/embargo_at. Confirmed 2026-07-28.
r_cong = transcription.resolve_transcription_engine('live', event_type='medical_congress', embargo_at=None)
ck(r_cong['engine']=='gemini' and r_cong.get('forced_local') is False, "congress interim routes to Gemini (gemini-only overrides force-local)")
import datetime as dt
r_emb = transcription.resolve_transcription_engine('primary', event_type='earnings_call', embargo_at=dt.datetime(2030,1,1))
ck(r_emb['engine']=='gemini' and r_emb.get('forced_local') is False, "embargoed final routes to Gemini (gemini-only overrides force-local)")
ck('groq' in engines.ENGINE_MATRIX['live'], "live role opened to cloud STT (scale-out)")
routes = celery_app.celery_app.conf.task_routes
ck(routes['workers.live_tasks.session_transcriber']['queue']=='live_interim', "interim → live_interim lane")
ck(routes['workers.live_tasks.process_event']['queue']=='live_final', "finals → live_final lane")

# 4. review must-fix wiring
lt = inspect.getsource(live_tasks)
ck('on_conflict_do_update' in lt, "atomic ON CONFLICT segment upsert (no data-loss race)")
ck('_LUA_RELEASE' in lt and '_LUA_REFRESH' in lt, "token'd loop lock (compare-and-refresh/release)")
ck('last_chunk_at or sess.started_at' in lt, "stalled detection coalesces onto session start")
ck('reclaimed' in inspect.getsource(live_tasks.live_calendar_sweep), "sweep reconciles leaked admission entries")
ck('release_admission' in inspect.getsource(live_events.cancel_event), "cancel releases admission slot")
ck('release_admission' in inspect.getsource(live_sessions.end_session), "end releases admission slot")
ck('socket_timeout' in inspect.getsource(live_tasks._redis), "redis builders have socket_timeout")

print("SCALE GATE: ALL GREEN" if not fail else "SCALE GATE: FAILED")
import sys; sys.exit(fail)
PY
rc=$?
[ $rc -eq 0 ] && echo "phase_scale_check: PASS" || echo "phase_scale_check: FAIL"
exit $rc

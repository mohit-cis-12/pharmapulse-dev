#!/usr/bin/env bash
# CI Scientists Live — master acceptance runner. Runs every durable gate and
# tallies pass/fail. Flags: SKIP_UI=1 skips the two Playwright gates (each rebuilds
# the bundle); RUN_HEAVY=1 adds the faster-whisper install gate (pip + model download).
set -uo pipefail
cd "$(dirname "$0")"

# Single-runner lock — the gates share ONE scratch DB name (live_selftest), so two
# concurrent suite runs collide (the earlier false failures). mkdir is atomic.
LOCK="/tmp/live_ext_gates.lock.d"
if ! mkdir "$LOCK" 2>/dev/null; then
  echo "A gate run is already in progress (pid $(cat "$LOCK/pid" 2>/dev/null)); aborting to avoid a scratch-DB collision."
  exit 1
fi
echo $$ > "$LOCK/pid"; trap 'rm -rf "$LOCK"' EXIT

# Pre-run cleanup: reap any leaked one-off container + force-drop a stale scratch DB
# left by a previously-killed run (its open connection would block DROP DATABASE).
_COMPOSE="../../../pharma_ci/docker-compose.yml"
docker ps -aq --filter "name=pharma_ci-api-run" | xargs -r docker rm -f >/dev/null 2>&1 || true
docker compose -f "$_COMPOSE" exec -T postgres sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -q -c "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname='"'"'live_selftest'"'"';" -c "DROP DATABASE IF EXISTS live_selftest;"' >/dev/null 2>&1 || true

FAST=(phase0t_check phase0_dblayer_check phase0_backend_check phase1_capture_check
      phase1b_transcriber_check phase2a_switching_check phase2b_structuring_check
      phase2c_ship_check phase2c_render_check phase3_review_check)
UI=(phase0_frontend_check phase1c_studio_check phase3_review_ui_check)
HEAVY=(phase1b_asr_check phase2d_incremental_check)
pass=0; fail=0; failed=""
run() {
  for g in "$@"; do
    printf "── %-30s " "$g"
    if bash "$g.sh" >"/tmp/gate_$g.log" 2>&1; then echo "PASS"; pass=$((pass+1))
    else echo "FAIL"; fail=$((fail+1)); failed="$failed $g"; tail -6 "/tmp/gate_$g.log"; fi
  done
}
run "${FAST[@]}"
[ "${SKIP_UI:-0}" = 1 ] || run "${UI[@]}"
[ "${RUN_HEAVY:-0}" = 1 ] && run "${HEAVY[@]}"
echo "════════ ${pass} passed · ${fail} failed${failed:+ (failed:${failed})} ════════"
[ $fail -eq 0 ]

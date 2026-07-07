#!/usr/bin/env bash
# Phase 1c (Studio) FRONTEND acceptance — DOCS 10 §3 / 06.
#  1. tsc --noEmit + production vite build to a throwaway dir (prod dist untouched).
#  2. Playwright (real Chromium, fake-media flags) drives the Studio against a
#     MOCKED backend with a FABRICATED getDisplayMedia stream (canvas+oscillator):
#     Go Live → Studio → share/start → the REAL recorder/detector/uploader/poll run →
#     live transcript populates, a chunk uploads, a slide renders via the authed
#     media proxy, Mark Q&A posts, End → processing.
# No backend rebuild, no prod dist overwrite. Exits non-zero on any failure.
set -euo pipefail
cd "$(dirname "$0")/../../.."
DIST="$(pwd)/tests/_auto/live_ext/.pw_dist"

echo "[phase1c-studio] 1/2 tsc + production build -> throwaway"
npm run lint
npx vite build --outDir "$DIST" --emptyOutDir --logLevel warn

echo "[phase1c-studio] 2/2 Playwright Studio E2E (fabricated capture stream)"
export PW_DIST="$DIST"
npx playwright test --config tests/_auto/live_ext/pw.config.ts -g "studio capture"

rm -rf "$DIST"
echo "PHASE1C STUDIO: ALL GREEN"

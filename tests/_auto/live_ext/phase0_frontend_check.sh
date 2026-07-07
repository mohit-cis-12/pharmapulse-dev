#!/usr/bin/env bash
# Phase 0 (foundation) FRONTEND acceptance — DOCS 18 §5 / 10.
#  1. tsc --noEmit (typecheck the new src/live/ + appMode/TopNav wiring).
#  2. Production vite build to a THROWAWAY dir (proves the bundle ships;
#     the prod ../dist mount is NEVER touched).
#  3. Playwright (real Chromium) drives the built bundle with a MOCKED backend:
#     login-bypass → Live Events tab → New Event → save → detail → back → list.
# No backend rebuild, no prod dist overwrite. Exits non-zero on any failure.
set -euo pipefail
cd "$(dirname "$0")/../../.."
DIST="$(pwd)/tests/_auto/live_ext/.pw_dist"

echo "[phase0-frontend] 1/3 tsc --noEmit"
npm run lint

echo "[phase0-frontend] 2/3 production build -> throwaway ($DIST)"
npx vite build --outDir "$DIST" --emptyOutDir --logLevel warn

echo "[phase0-frontend] 3/3 Playwright E2E (built bundle + mocked backend)"
export PW_DIST="$DIST"
npx playwright test --config tests/_auto/live_ext/pw.config.ts -g "schedule a live event"

rm -rf "$DIST"
echo "PHASE0 FRONTEND: ALL GREEN"

#!/usr/bin/env bash
# Phase 3 REVIEW/SHIP UI acceptance — DOCS 10 ReviewPage/ShipDialog. Playwright
# (real Chromium) drives the built bundle with a MOCKED backend: EventPage(ready)
# → "Review & Ship" → ReviewPage tabs → edit exec summary → Save (PATCH) →
# Finalize → Ship dialog → Ship. Proves the previously UI-unreachable review→ship
# loop is completable in the product. No backend rebuild, no prod dist overwrite.
set -euo pipefail
cd "$(dirname "$0")/../../.."
DIST="$(pwd)/tests/_auto/live_ext/.pw_dist_review"

echo "[phase3-review-ui] 1/3 tsc --noEmit"
npm run lint

echo "[phase3-review-ui] 2/3 production build -> throwaway ($DIST)"
npx vite build --outDir "$DIST" --emptyOutDir --logLevel warn

echo "[phase3-review-ui] 3/3 Playwright E2E (built bundle + mocked backend)"
export PW_DIST="$DIST"
npx playwright test --config tests/_auto/live_ext/pw.config.ts -g "review and ship a captured event"

rm -rf "$DIST"
echo "PHASE3 REVIEW UI: ALL GREEN"

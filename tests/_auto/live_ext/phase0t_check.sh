#!/usr/bin/env bash
# Phase 0-T acceptance — TEXT provider-switching (DOCS 18 §5 "Phase 0-T").
# Runs the edited app/ against the live DB via a mounted one-off container
# (no prod rebuild). Exits non-zero on any failed assertion.
set -euo pipefail
cd "$(dirname "$0")/../../.."          # repo root
export MSYS_NO_PATHCONV=1
SRC="/$(pwd)/pharma_ci/app"
echo "[phase0t] mounting $SRC -> /app/app (read-only) over the api image"

docker compose -f pharma_ci/docker-compose.yml run --rm --no-deps -T \
  -v "${SRC}:/app/app:ro" api python - <<'PYEOF'
import sys
import app.llm as L, app.schemas.ai_config as S
from app.api.ai_settings import update_ai_profile, get_ai_settings
from app.schemas.ai_config import AIProfileUpdate
from fastapi import HTTPException

fails = []
def check(cond, msg):
    print(("  ok  " if cond else " FAIL ") + msg)
    if not cond: fails.append(msg)

# 1. new profiles registered
check('event_structuring' in S.VALID_PROFILES, "event_structuring in VALID_PROFILES")
check('event_exec_summary' in S.VALID_PROFILES, "event_exec_summary in VALID_PROFILES")
# 2. cost-conscious defaults (18 §7 / 17 §3.1)
d = L._profile_defaults('event_structuring')
check((d['provider'], d['model']) == ('deepseek', 'deepseek-v4-flash'), f"event_structuring default = deepseek/deepseek-v4-flash (got {d['provider']}/{d['model']})")
e = L._profile_defaults('event_exec_summary')
check((e['provider'], e['model']) == ('gemini', 'gemini-flash-latest'), f"event_exec_summary default = gemini/gemini-flash-latest (got {e['provider']}/{e['model']})")
# 3. GET /ai-settings exposes both, existing profiles intact (regression)
out = get_ai_settings()
check(out.event_structuring.model == 'deepseek-v4-flash', "GET /ai-settings returns event_structuring")
check(out.event_exec_summary.model == 'gemini-flash-latest', "GET /ai-settings returns event_exec_summary")
check(all(hasattr(out, p) for p in ['collation','alert','scrape','embeddings']), "existing 4 profiles still present")
# 4. validator: bogus -> 404, valid new profile passes the profile gate
try:
    update_ai_profile('bogus_profile', AIProfileUpdate(provider='ollama', model='x'), db=None)
    check(False, "PUT bogus_profile -> 404")
except HTTPException as ex:
    check(ex.status_code == 404, f"PUT bogus_profile -> 404 (got {ex.status_code})")
try:
    update_ai_profile('event_structuring', AIProfileUpdate(provider='ollama', model='gemma3:4b'), db=None)
    check(False, "event_structuring reached db layer")   # should raise AttributeError on db=None
except HTTPException as ex:
    check(False, f"event_structuring wrongly rejected by validator ({ex.status_code})")
except AttributeError:
    check(True, "event_structuring passes validator (reaches db layer)")

print()
if fails:
    print(f"PHASE0T: {len(fails)} FAILURE(S)"); sys.exit(1)
print("PHASE0T: ALL GREEN"); sys.exit(0)
PYEOF

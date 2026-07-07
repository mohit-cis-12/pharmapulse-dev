#!/usr/bin/env bash
# DEPLOYED-stack check-in — real authenticated HTTP round-trip against the LIVE api
# (http://127.0.0.1:8000), proving the deployed /live backend + catalyst sync + RBAC
# work against the real prod DB. Creates a DEPLOYCHECK- event and DELETES it after
# (admin delete, never-shipped) so no residue is left. Exits non-zero on any failure.
set -uo pipefail
API="${API:-http://127.0.0.1:8000}"
COMPOSE="$(cd "$(dirname "$0")/../../.." && pwd)/pharma_ci/docker-compose.yml"
STAMP="DEPLOYCHECK-$$"
fail=0; ck() { if [ "$1" = "$2" ]; then echo "  ok  $3"; else echo " FAIL $3 (got '$1' want '$2')"; fail=1; fi; }

TOKEN=$(docker compose -f "$COMPOSE" exec -T api python -c "
from app.database import SessionLocal
from app.models.user import User, UserRole
from app.security import create_access_token
from sqlalchemy import select
with SessionLocal() as db:
    u=db.execute(select(User).where(User.role==UserRole.admin, User.is_active.is_(True)).limit(1)).scalar_one_or_none()
    print(create_access_token(str(u.id)) if u else '')
" 2>/dev/null | tr -d '\r' | grep -E '^ey' | tail -1)
[ -n "$TOKEN" ] && echo "  ok  minted admin token" || { echo " FAIL no token"; exit 1; }
AUTH="Authorization: Bearer $TOKEN"

# config
FK=$(curl -s -H "$AUTH" "$API/live/config" | python -c "import sys,json;print(json.load(sys.stdin)['feed_keys'][0]['key'])" 2>/dev/null)
[ -n "$FK" ] && echo "  ok  GET /live/config (feed_key=$FK)" || { echo " FAIL /live/config"; exit 1; }

# create
RESP=$(curl -s -o /tmp/dc_create.json -w "%{http_code}" -X POST -H "$AUTH" -H "Content-Type: application/json" \
  -d "{\"title\":\"$STAMP\",\"company\":\"DeployCheck Co\",\"event_type\":\"earnings_call\",\"feed_keys\":[\"$FK\"],\"starts_at_local\":\"2026-07-29T17:00:00\",\"timezone\":\"Asia/Kolkata\",\"duration_min\":60}" \
  "$API/live/events")
ck "$RESP" "201" "POST /live/events -> 201"
# NB: read via stdin pipe — native-Windows python can't resolve the MSYS /tmp path.
EID=$(cat /tmp/dc_create.json | python -c "import sys,json;print(json.load(sys.stdin)['id'])" 2>/dev/null)
SA=$(cat /tmp/dc_create.json | python -c "import sys,json;print(json.load(sys.stdin)['starts_at'])" 2>/dev/null)
case "$SA" in 2026-07-29T11:30:00*) echo "  ok  17:00 Asia/Kolkata -> 11:30 UTC";; *) echo " FAIL tz conv ($SA)"; fail=1;; esac

# list includes it
INLIST=$(curl -s -H "$AUTH" "$API/live/events?feed_key=$FK" | python -c "import sys,json;print(any(i['id']=='$EID' for i in json.load(sys.stdin)['items']))" 2>/dev/null)
ck "$INLIST" "True" "GET /live/events includes it"

# detail
DET=$(curl -s -o /tmp/dc_det.json -w "%{http_code}" -H "$AUTH" "$API/live/events/$EID"); ck "$DET" "200" "GET /live/events/{id} -> 200"

# patch notes
PN=$(curl -s -X PATCH -H "$AUTH" -H "Content-Type: application/json" -d '{"notes":"deploy check"}' "$API/live/events/$EID" | python -c "import sys,json;print(json.load(sys.stdin)['notes'])" 2>/dev/null)
ck "$PN" "deploy check" "PATCH notes"

# catalyst synced?
CAT=$(docker compose -f "$COMPOSE" exec -T postgres sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -tc "SELECT catalyst_type FROM catalysts WHERE dedup_key='"'"'live_event:'"'"'||'"'"''"$EID"''"'"';"' 2>/dev/null | tr -d ' ')
ck "$CAT" "earnings" "catalyst-calendar row synced"

# cancel
CN=$(curl -s -X POST -H "$AUTH" "$API/live/events/$EID/cancel" | python -c "import sys,json;print(json.load(sys.stdin)['status'])" 2>/dev/null)
ck "$CN" "cancelled" "POST /cancel -> cancelled"

# cleanup: admin delete (never shipped) + drop the catalyst
DL=$(curl -s -o /dev/null -w "%{http_code}" -X DELETE -H "$AUTH" "$API/live/events/$EID"); ck "$DL" "200" "DELETE (cleanup) -> 200"
docker compose -f "$COMPOSE" exec -T postgres sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -q -c "DELETE FROM catalysts WHERE dedup_key='"'"'live_event:'"'"'||'"'"''"$EID"''"'"';"' >/dev/null 2>&1

[ $fail -eq 0 ] && echo "DEPLOYED API CHECK: ALL GREEN" || { echo "DEPLOYED API CHECK: FAILED"; exit 1; }

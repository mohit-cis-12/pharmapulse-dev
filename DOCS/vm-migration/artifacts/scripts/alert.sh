#!/usr/bin/env bash
# alert.sh — send one alert. Called by ci-alert@.service (OnFailure handler)
# and usable by hand.
#
#   bash alert.sh ci-backup.service          # report a failed unit
#   bash alert.sh "custom subject" "body"    # arbitrary alert
#
# Configure in /etc/ci/ci.conf:
#   ALERT_EMAIL=ops@example.com
#   SLACK_WEBHOOK=https://hooks.slack.com/services/...
#
# Never exits non-zero on a delivery failure — an alerting script that fails
# loudly inside an OnFailure handler produces a failure loop.

set -uo pipefail
CI_ENV="${CI_ENV:-prod}"
for f in "/etc/ci/${CI_ENV}.conf" /etc/ci/ci.conf; do
  if [[ -f "$f" ]]; then . "$f"; break; fi
done

ALERT_EMAIL="${ALERT_EMAIL:-}"
SLACK_WEBHOOK="${SLACK_WEBHOOK:-}"
HOST="$(hostname)"
NOW="$(date -u +%Y-%m-%dT%H:%M:%SZ)"

if [[ $# -ge 2 ]]; then
  SUBJECT="[CI] $1 on $HOST"
  BODY="host: $HOST
time: $NOW

$2"
else
  UNIT="${1:-unknown.unit}"
  SUBJECT="[CI] FAILED: $UNIT on $HOST"
  BODY="unit: $UNIT
host: $HOST
time: $NOW

$(systemctl status "$UNIT" --no-pager -l -n 40 2>&1)

$(journalctl -u "$UNIT" -n 40 --no-pager 2>&1)"
fi

logger -t ci-alert "$SUBJECT"

DELIVERED=0

if [[ -n "$ALERT_EMAIL" ]] && command -v mail >/dev/null 2>&1; then
  printf '%s\n' "$BODY" | mail -s "$SUBJECT" "$ALERT_EMAIL" && DELIVERED=1
fi

if [[ -n "$SLACK_WEBHOOK" ]] && command -v jq >/dev/null 2>&1; then
  PAYLOAD="$(jq -Rn --arg t "$SUBJECT" --arg b "$BODY" '{text: ($t + "\n```" + $b + "```")}')"
  curl -fsS --max-time 15 -X POST -H 'Content-Type: application/json' \
       --data "$PAYLOAD" "$SLACK_WEBHOOK" >/dev/null && DELIVERED=1
fi

if [[ $DELIVERED -eq 0 ]]; then
  # Last resort: at least land it in the journal and on disk so a human
  # reading the box later finds it.
  logger -t ci-alert "NO DELIVERY CHANNEL CONFIGURED — alert only in the journal"
  mkdir -p /var/log/ci
  { echo "=== $NOW $SUBJECT"; printf '%s\n\n' "$BODY"; } >> /var/log/ci/alerts.log 2>/dev/null
fi

exit 0

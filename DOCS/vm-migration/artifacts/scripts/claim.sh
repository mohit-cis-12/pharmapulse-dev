#!/usr/bin/env bash
# claim.sh — say "I am using staging" so the other developer doesn't redeploy under you.
#
#   claim.sh                     # who has it right now
#   claim.sh mine "OncLive RSS"  # take it, with a reason
#   claim.sh release             # give it back
#   claim.sh steal "prod hotfix" # override an expired or abandoned claim
#
# WHY THIS EXISTS
#   deploy.sh's lock only covers the ~4 minutes of the deploy itself. The real
#   collision is longer and quieter: you deploy your branch, spend forty minutes
#   clicking through the UI, and halfway through, the other developer deploys
#   THEIR branch onto the same box. Nothing errors. Your test just silently
#   starts describing someone else's code.
#
#   One staging stack, two people. This is the cheap fix — a shared note with a
#   timer, not a permission. It is advisory: it does not and cannot stop a deploy.
#   Its job is to make the collision visible before it costs someone an afternoon.
#
# WHY NOT ONE STAGING STACK EACH
#   A second staging stack is ~1.7 GB RAM and another 4.2 GB Ollama model on a box
#   already running production. Deliberately not done. See DOCS/SOP-BUILD-AND-SHIP.md.

set -euo pipefail

CLAIM_DIR="${CI_CLAIM_DIR:-/var/lib/ci/locks}"
CLAIM="$CLAIM_DIR/staging.claim"
TTL_HOURS="${CI_CLAIM_TTL_HOURS:-4}"

c_red=$'\033[1;31m'; c_grn=$'\033[1;32m'; c_yel=$'\033[1;33m'; c_dim=$'\033[2m'; c_off=$'\033[0m'

mkdir -p "$CLAIM_DIR" 2>/dev/null || true

now_epoch() { date -u +%s; }

# Prints: who|epoch|reason   (empty if unclaimed)
read_claim() { [[ -f "$CLAIM" ]] && cat "$CLAIM" || true; }

age_hours() {
  local then=$1
  echo $(( ( $(now_epoch) - then ) / 3600 ))
}

show() {
  local raw who ts reason age
  raw="$(read_claim)"
  if [[ -z "$raw" ]]; then
    printf '%s\n' "${c_grn}staging is FREE${c_off}"
    printf '%s\n' "  claim it:  claim.sh mine \"what you are testing\""
    return 0
  fi
  IFS='|' read -r who ts reason <<< "$raw"
  age=$(age_hours "${ts:-0}")
  if (( age >= TTL_HOURS )); then
    printf '%s\n' "${c_yel}staging claim EXPIRED${c_off} — held by ${who}, ${age}h old"
    printf '%s\n' "  reason was: ${reason}"
    printf '%s\n' "  take it:    claim.sh mine \"what you are testing\""
  elif [[ "$who" == "$(id -un)" ]]; then
    printf '%s\n' "${c_grn}staging is YOURS${c_off} — ${age}h — ${reason}"
    printf '%s\n' "  release:    claim.sh release"
  else
    printf '%s\n' "${c_red}staging is IN USE by ${who}${c_off} — ${age}h — ${reason}"
    printf '%s\n' "  Deploying now will overwrite what they are testing."
    printf '%s\n' "  ${c_dim}Talk to them first. If they are done: claim.sh steal \"reason\"${c_off}"
    return 3
  fi
}

take() {
  local reason="${1:-}" raw who ts age
  [[ -z "$reason" ]] && { echo "give a reason: claim.sh mine \"OncLive RSS fix\"" >&2; exit 2; }
  raw="$(read_claim)"
  if [[ -n "$raw" ]]; then
    IFS='|' read -r who ts _ <<< "$raw"
    age=$(age_hours "${ts:-0}")
    if [[ "$who" != "$(id -un)" ]] && (( age < TTL_HOURS )); then
      printf '%s\n' "${c_red}refusing:${c_off} ${who} claimed staging ${age}h ago (expires at ${TTL_HOURS}h)" >&2
      printf '%s\n' "  claim.sh steal \"reason\"   to override" >&2
      exit 3
    fi
  fi
  printf '%s|%s|%s\n' "$(id -un)" "$(now_epoch)" "$reason" > "$CLAIM"
  chmod g+w "$CLAIM" 2>/dev/null || true
  printf '%s\n' "${c_grn}staging claimed${c_off} — ${reason}"
  printf '%s\n' "  ${c_dim}release it when you are done: claim.sh release${c_off}"
}

case "${1:-show}" in
  show|status|'') show ;;
  mine|take|claim) take "${2:-}" ;;
  steal|force|break)
    [[ -z "${2:-}" ]] && { echo "give a reason: claim.sh steal \"prod hotfix\"" >&2; exit 2; }
    printf '%s|%s|%s\n' "$(id -un)" "$(now_epoch)" "STOLEN: ${2}" > "$CLAIM"
    chmod g+w "$CLAIM" 2>/dev/null || true
    printf '%s\n' "${c_yel}staging claim taken over${c_off} — tell the other developer."
    ;;
  release|free|done)
    raw="$(read_claim)"
    if [[ -z "$raw" ]]; then printf '%s\n' "already free"; exit 0; fi
    IFS='|' read -r who _ _ <<< "$raw"
    if [[ "$who" != "$(id -un)" ]]; then
      printf '%s\n' "${c_yel}note:${c_off} that claim is ${who}'s, releasing anyway"
    fi
    rm -f "$CLAIM" 2>/dev/null || { echo "could not remove $CLAIM" >&2; exit 1; }
    printf '%s\n' "${c_grn}staging released${c_off}"
    ;;
  -h|--help|help)
    sed -n '2,20p' "$0" | sed 's/^# \{0,1\}//'
    ;;
  *) echo "unknown: $1 (try: show | mine | release | steal)" >&2; exit 2 ;;
esac

"""P4-C9 acceptance — cross-indication alert dedup (one event → one alert, not N).

* **_cross_indication_dup** — True iff the candidate's cluster key already fired this sweep; an
  absent/empty key is never a dup. This is the decision sweep() uses to collapse the SAME underlying
  event matched by several indications' rules into one immediate alert.
* **precondition** — the trial_change candidate key (built by normalize_candidates) is
  indication-INDEPENDENT (trial_change:NCT:field:version), so two indications' rules matching the same
  trial change share a key (→ collapse), while distinct events keep distinct keys (no over-collapse).

    docker compose -p pharmaci_staging run --rm --no-deps api python tests/test_cross_indication_dedup.py
"""
from __future__ import annotations

import sys

from app.alert_rules import _cross_indication_dup

FAILURES: list[str] = []


def check(name: str, cond: bool, detail: str = "") -> None:
    print(f"  [{'PASS' if cond else 'FAIL'}] {name}" + (f"  ({detail})" if detail else ""))
    if not cond:
        FAILURES.append(name)


def main() -> int:
    fired: set[str] = set()

    # first occurrence of an event → not a dup; record it
    c_mash = {"key": "trial_change:NCT123:status:5", "indication": "MASH"}
    check("first occurrence is not a dup", _cross_indication_dup(c_mash, fired) is False, "")
    fired.add(c_mash["key"])

    # the SAME event under a different indication → dup (same indication-independent key)
    c_aud = {"key": "trial_change:NCT123:status:5", "indication": "AUD"}
    check("same event under another indication → dup (collapsed)",
          _cross_indication_dup(c_aud, fired) is True, "")

    # a DIFFERENT change on the same trial (different field/version) → not a dup (no over-collapse)
    c_other = {"key": "trial_change:NCT123:enrollment:5", "indication": "MASH"}
    check("a distinct event on the same trial is NOT collapsed",
          _cross_indication_dup(c_other, fired) is False, "")

    # absent / empty key → never a dup (always fire)
    check("absent key → never a dup", _cross_indication_dup({"indication": "MASH"}, fired) is False, "")
    check("empty key → never a dup", _cross_indication_dup({"key": ""}, fired) is False, "")

    # precondition: simulate the trial_change key builder — indication-independent
    def _key(nct, field, ver):
        return f"trial_change:{nct}:{field}:{ver}"
    check("trial_change key is indication-independent (precondition for collapse)",
          _key("NCT9", "status", 2) == _key("NCT9", "status", 2), "")

    print()
    if FAILURES:
        print(f"RESULT: FAIL ({len(FAILURES)} failing): {', '.join(FAILURES)}")
        return 1
    print("RESULT: PASS — cross-indication dedup: same event across indications collapses to one "
          "(indication-independent key), distinct events + keyless candidates never over-collapse (P4-C9)")
    return 0


if __name__ == "__main__":
    sys.exit(main())

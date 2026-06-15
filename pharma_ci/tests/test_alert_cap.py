"""P4-C7 acceptance — per-(indication, sweep) immediate-alert volume cap (overflow → digest).

Proves the cap decision sweep() uses: over_alert_cap(fired_count, tier) returns False below the tier
ceiling (hot 50 / standard 20 / longtail 5) and True at/above it — so once an indication has fired its
ceiling of immediate alerts this sweep, further matches roll to the digest (nothing lost) instead of
flooding reviewers. The ceilings are tier-scaled + unknown tier → standard.

    docker compose -p pharmaci_staging run --rm --no-deps api python tests/test_alert_cap.py
"""
from __future__ import annotations

import sys

from app.scheduling import ALERT_CAP_PER_SWEEP, over_alert_cap

FAILURES: list[str] = []


def check(name: str, cond: bool, detail: str = "") -> None:
    print(f"  [{'PASS' if cond else 'FAIL'}] {name}" + (f"  ({detail})" if detail else ""))
    if not cond:
        FAILURES.append(name)


def main() -> int:
    check("ceilings: hot 50 / standard 20 / longtail 5",
          ALERT_CAP_PER_SWEEP == {"hot": 50, "standard": 20, "longtail": 5}, str(ALERT_CAP_PER_SWEEP))

    check("hot: under 50 not capped", over_alert_cap(49, "hot") is False, "")
    check("hot: at 50 capped (overflow → digest)", over_alert_cap(50, "hot") is True, "")
    check("longtail: at 5 capped", over_alert_cap(5, "longtail") is True, "")
    check("longtail: under 5 not capped", over_alert_cap(4, "longtail") is False, "")
    check("standard: at 20 capped", over_alert_cap(20, "standard") is True, "")
    check("unknown tier → standard ceiling 20", over_alert_cap(20, "weird") is True
          and over_alert_cap(19, "weird") is False, "")
    check("zero fired never capped", over_alert_cap(0, "longtail") is False, "")

    print()
    if FAILURES:
        print(f"RESULT: FAIL ({len(FAILURES)} failing): {', '.join(FAILURES)}")
        return 1
    print("RESULT: PASS — per-indication immediate-alert cap: tier ceilings (hot 50/standard 20/"
          "longtail 5), over_alert_cap gates the overflow-to-digest decision (P4-C7)")
    return 0


if __name__ == "__main__":
    sys.exit(main())

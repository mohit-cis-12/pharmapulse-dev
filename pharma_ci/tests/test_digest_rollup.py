"""P4-C8 acceptance — digest rollup grouping (by rule, default; by indication, flag on).

group_digest_items is the pure decision flush_digest uses: by_indication=False groups items by their
rule (today's one-digest-per-rule), by_indication=True groups by their candidate's indication (one
rolled-up digest per indication across all rules) — so a user owning many indications gets one digest
per indication, not one per rule. Items with no indication fall into '(unassigned)'.

    docker compose -p pharmaci_staging run --rm --no-deps api python tests/test_digest_rollup.py
"""
from __future__ import annotations

import sys
import uuid

from app.alert_rules import group_digest_items

FAILURES: list[str] = []


def check(name: str, cond: bool, detail: str = "") -> None:
    print(f"  [{'PASS' if cond else 'FAIL'}] {name}" + (f"  ({detail})" if detail else ""))
    if not cond:
        FAILURES.append(name)


class _Item:  # lightweight stand-in (group_digest_items only reads rule_id + detail)
    def __init__(self, rule_id, indication):
        self.rule_id = rule_id
        self.detail = {"indication": indication} if indication is not None else {}


def main() -> int:
    rA, rB = uuid.uuid4(), uuid.uuid4()
    # 2 rules, each firing items across MASH + AUD; one item with no indication
    items = [
        _Item(rA, "MASH"), _Item(rA, "AUD"), _Item(rB, "MASH"), _Item(rB, "MASH"), _Item(rB, None),
    ]

    # ── by rule (default) ──
    by_rule = group_digest_items(items, by_indication=False)
    check("by_rule: one group per rule", set(by_rule) == {("rule", rA), ("rule", rB)}, str(set(by_rule)))
    check("by_rule: rule A has 2 items, rule B has 3",
          len(by_rule[("rule", rA)]) == 2 and len(by_rule[("rule", rB)]) == 3, "")

    # ── by indication (flag on) ──
    by_ind = group_digest_items(items, by_indication=True)
    check("by_indication: one group per indication (MASH, AUD, unassigned)",
          set(by_ind) == {("ind", "MASH"), ("ind", "AUD"), ("ind", "(unassigned)")}, str(set(by_ind)))
    check("by_indication: MASH digest rolls up 3 items ACROSS both rules",
          len(by_ind[("ind", "MASH")]) == 3, str(len(by_ind[("ind", "MASH")])))
    check("by_indication: AUD has 1, unassigned has 1",
          len(by_ind[("ind", "AUD")]) == 1 and len(by_ind[("ind", "(unassigned)")]) == 1, "")
    check("by_indication produces FEWER groups than items (rollup)",
          len(by_ind) < len(items), f"{len(by_ind)} groups for {len(items)} items")

    print()
    if FAILURES:
        print(f"RESULT: FAIL ({len(FAILURES)} failing): {', '.join(FAILURES)}")
        return 1
    print("RESULT: PASS — digest rollup: by-rule (default) vs by-indication (flag) grouping; indication "
          "rollup collapses items across rules into one digest per indication (P4-C8)")
    return 0


if __name__ == "__main__":
    sys.exit(main())

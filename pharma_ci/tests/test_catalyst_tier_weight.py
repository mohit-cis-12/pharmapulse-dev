"""P4-D3 acceptance — tier-weighted catalyst budget allocation (spend the flat budget on hot first).

_tier_weighted_select keeps the top `limit` of a recency-ordered candidate pool with hot-indication
articles first (so the fixed global catalyst LLM budget favors hot indications), while:
* the selected count never exceeds `limit` (LLM cost stays flat — the D2 guarantee holds);
* recency order is preserved WITHIN a tier (stable sort);
* an unscoped article ranks as standard (middle).

    docker compose -p pharmaci_staging run --rm --no-deps api python tests/test_catalyst_tier_weight.py
"""
from __future__ import annotations

import sys

from app.catalyst_extract import _article_tier, _tier_weighted_select

FAILURES: list[str] = []


def check(name: str, cond: bool, detail: str = "") -> None:
    print(f"  [{'PASS' if cond else 'FAIL'}] {name}" + (f"  ({detail})" if detail else ""))
    if not cond:
        FAILURES.append(name)


class _An:
    def __init__(self, indications):
        self.indications = indications


def main() -> int:
    tiers = {"HOT1": "hot", "LT1": "longtail", "STD1": "standard"}

    check("_article_tier: fastest among indications", _article_tier(_An(["LT1", "HOT1"]), tiers) == "hot", "")
    check("_article_tier: unscoped → standard", _article_tier(_An([]), tiers) == "standard", "")
    check("_article_tier: unknown indication → standard", _article_tier(_An(["NOPE"]), tiers) == "standard", "")

    # recency-ordered pool (id encodes recency: lower = more recent), mixed tiers
    pool = [
        (0, _An(["LT1"])),   # longtail, most recent
        (1, _An(["STD1"])),  # standard
        (2, _An(["HOT1"])),  # hot
        (3, _An(["HOT1"])),  # hot, older
        (4, _An(["LT1"])),   # longtail
    ]
    sel = _tier_weighted_select(pool, tiers, limit=3)
    check("budget cap respected (≤ limit selected → cost flat)", len(sel) == 3, str(len(sel)))
    ids = [r[0] for r in sel]
    check("hot-indication articles fill the budget first", ids[:2] == [2, 3], str(ids))
    check("recency preserved within a tier (id 2 before 3)", ids.index(2) < ids.index(3), str(ids))
    check("a standard article fills the remaining slot before longtail", ids[2] == 1, str(ids))

    # limit larger than pool → returns all (no crash)
    check("limit ≥ pool returns all", len(_tier_weighted_select(pool, tiers, limit=99)) == 5, "")

    print()
    if FAILURES:
        print(f"RESULT: FAIL ({len(FAILURES)} failing): {', '.join(FAILURES)}")
        return 1
    print("RESULT: PASS — tier-weighted catalyst selection: hot-first within a fixed budget, recency "
          "preserved within tier, count ≤ limit (cost flat) (P4-D3)")
    return 0


if __name__ == "__main__":
    sys.exit(main())

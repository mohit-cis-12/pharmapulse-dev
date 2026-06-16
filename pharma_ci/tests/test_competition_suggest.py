"""P5-B1 acceptance — data-driven competition-group suggestion from real landscape sponsors.

Against the live MASH landscape (real CT.gov sponsors), suggest_competition_groups must return the
4-group shape, partition every sponsor into exactly one group, put only big-pharma names in the
"Large pharma" group, and draw members only from actual landscape sponsor_norms — all without the
hardcoded DEFAULTS dict and without an LLM. A synthetic indication exercises the phase-based
key/emerging split deterministically.

    docker compose -p pharmaci_staging run --rm --no-deps api python tests/test_competition_suggest.py
"""
from __future__ import annotations

import sys

from sqlalchemy import select, text

from app.competition_suggest import _is_large_pharma, suggest_competition_groups
from app.database import SessionLocal
from app.models.intelligence import LandscapeTrial

FAILURES: list[str] = []
_IND = "ZZB1"


def check(name: str, cond: bool, detail: str = "") -> None:
    print(f"  [{'PASS' if cond else 'FAIL'}] {name}" + (f"  ({detail})" if detail else ""))
    if not cond:
        FAILURES.append(name)


def main() -> int:
    db = SessionLocal()
    try:
        # ── live MASH (real sponsors) ──
        groups = suggest_competition_groups(db, "MASH")
        check("MASH: returns 4 groups numbered 1-4",
              [g["group_no"] for g in groups] == [1, 2, 3, 4], str([g["group_no"] for g in groups]))
        all_members = [m for g in groups for m in g["members"]]
        check("MASH: no sponsor appears in two groups", len(all_members) == len(set(all_members)),
              f"{len(all_members)} vs {len(set(all_members))}")
        real_sponsors = {s for (s,) in db.execute(
            select(LandscapeTrial.sponsor_norm).where(LandscapeTrial.indication == "MASH",
                                                      LandscapeTrial.sponsor_norm.isnot(None)).distinct()
        ).all()}
        check("MASH: every suggested member is a real landscape sponsor",
              all(m in real_sponsors for m in all_members), "")
        large_group = next(g for g in groups if g["group_no"] == 2)
        check("MASH: the Large-pharma group contains only big-pharma names",
              all(_is_large_pharma(m) for m in large_group["members"]), str(large_group["members"][:5]))

        # ── synthetic: deterministic phase split (key ≥ P2, emerging < P2) ──
        seeds = [
            ("NCT-ZZ-1", "Focusedco", 3, 3),   # focused, phase 3 → key
            ("NCT-ZZ-2", "Focusedco", 3, 2),
            ("NCT-ZZ-3", "Tinybio", 1, 1),     # focused, phase 1 → emerging
            ("NCT-ZZ-4", "Pfizer", 4, 4),      # large pharma
        ]
        for nct, sponsor, ph_rank, _ in seeds:
            db.add(LandscapeTrial(nct_id=nct, indication=_IND, sponsor_norm=sponsor.lower(),
                                  sponsor_raw=sponsor, phase=f"PHASE{ph_rank}", phase_rank=ph_rank))
        db.commit()
        g = {x["group_no"]: x["members"] for x in suggest_competition_groups(db, _IND)}
        check("synthetic: focused phase-3 sponsor → Key group",
              "focusedco" in g[1], str(g[1]))
        check("synthetic: focused phase-1 sponsor → Emerging group",
              "tinybio" in g[3], str(g[3]))
        check("synthetic: Pfizer → Large pharma group", "pfizer" in g[2], str(g[2]))
    finally:
        db.execute(text("DELETE FROM landscape_trials WHERE indication = :i"), {"i": _IND})
        db.commit()
        db.close()

    print()
    if FAILURES:
        print(f"RESULT: FAIL ({len(FAILURES)} failing): {', '.join(FAILURES)}")
        return 1
    print("RESULT: PASS — data-driven competition-group suggestion: 4 groups from real landscape "
          "sponsors, disjoint, big-pharma bucketed, phase-split key/emerging (P5-B1)")
    return 0


if __name__ == "__main__":
    sys.exit(main())

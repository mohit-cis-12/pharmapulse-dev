"""P5-A1/A2/A8 acceptance — live-graph skill background (flag-gated; corpus is the default).

* **live_background** — assembles the indication's landscape competitors (+ accumulated intel when
  present) into a background block with a context score; empty/thin → low score.
* **_build_background** — flag OFF uses the closed-corpus path (rule header 'CLOSED-CORPUS …', today's
  behavior); flag ON + a db uses live_background with the 'GROUNDED-CONTEXT' rule and marks
  preliminary when the score is below threshold (A8).

Seeds a throwaway indication with landscape sponsors; self-cleaning. (run_skill's LLM call is not
exercised — the background-resolution is the testable behavior.)
    docker compose -p pharmaci_staging run --rm --no-deps api python tests/test_live_background.py
"""
from __future__ import annotations

import sys

from sqlalchemy import text

from app import skills_runtime as SR
from app.config import settings
from app.database import SessionLocal
from app.models.intelligence import LandscapeTrial
from app.models.therapy_area import TherapyArea

FAILURES: list[str] = []
_IND = "ZZAG"


def check(name: str, cond: bool, detail: str = "") -> None:
    print(f"  [{'PASS' if cond else 'FAIL'}] {name}" + (f"  ({detail})" if detail else ""))
    if not cond:
        FAILURES.append(name)


class _Skill:
    id = "zz-skill"
    instructions = "Write the alert."
    companies_dir = None

    def __getattr__(self, _):  # match_company_profile reads _index.md via _index_aliases(skill)
        return None


def main() -> int:
    original = settings.live_graph_context
    db = SessionLocal()
    try:
        db.add(TherapyArea(key=_IND, label="zz ag", position=870, enabled=False, activity_tier="hot"))
        for i, sp in enumerate(["AcmeBio", "BetaPharma", "Pfizer"]):
            db.add(LandscapeTrial(nct_id=f"NCT-ZZAG-{i}", indication=_IND, sponsor_norm=sp.lower(),
                                  sponsor_raw=sp, phase="PHASE3", phase_rank=3))
        db.commit()

        # ── live_background assembly ──
        block, score = SR.live_background(db, names=[], indication=_IND)
        check("live_background lists the indication's landscape competitors",
              "Competitors active in ZZAG" in block and "acmebio" in block.lower(), block[:80])
        check("score reflects competitor context found", score >= 1.0, str(score))
        empty_block, empty_score = SR.live_background(db, names=[], indication="ZZNOIND")
        check("no indication data → empty block, low score", empty_block == "" and empty_score == 0.0, "")

        # ── _build_background dispatch ──
        settings.live_graph_context = False
        # flag OFF + no db → the original closed-corpus path (no live graph to fall back to)
        _bg0, rule_nodb, _co0, _p0 = SR._build_background(_Skill(), "T", "B", ["AcmeBio"], "", None, _IND)
        check("flag OFF + no db → closed-corpus rule header (original path preserved)",
              rule_nodb == "CLOSED-CORPUS BACKGROUND (the ONLY background you may use)", rule_nodb)
        # flag OFF + db + indication + corpus MISS → live-graph FALLBACK. P5-A genericization: a
        # category-generic skill firing on a non-native indication (its frozen corpus has no match)
        # still gets grounded per-indication context instead of an empty closed-corpus background.
        bg_off, rule_off, _co, prelim_off = SR._build_background(
            _Skill(), "T", "B", ["AcmeBio"], "", db, _IND)
        check("flag OFF + corpus miss + db → live-graph fallback (genericization)",
              rule_off.startswith("GROUNDED-CONTEXT"), rule_off[:30])

        settings.live_graph_context = True
        bg_on, rule_on, _co2, prelim_on = SR._build_background(
            _Skill(), "T", "B", ["AcmeBio"], "", db, _IND)
        check("flag ON + db → grounded-context rule + live competitors in background",
              rule_on.startswith("GROUNDED-CONTEXT") and "Competitors active in ZZAG" in bg_on, rule_on[:30])

        # thin context → preliminary (A8): an indication with no landscape + no intel
        db.add(TherapyArea(key="ZZAGTHIN", label="thin", position=871, enabled=False))
        db.commit()
        _bg, _r, _c, prelim_thin = SR._build_background(_Skill(), "T", "B", [], "", db, "ZZAGTHIN")
        check("A8: thin live context → preliminary flag set", prelim_thin is True, "")
    finally:
        settings.live_graph_context = original
        db.execute(text("DELETE FROM landscape_trials WHERE indication = :i"), {"i": _IND})
        db.execute(text("DELETE FROM therapy_areas WHERE key LIKE 'ZZAG%'"))
        db.commit()
        db.close()

    print()
    if FAILURES:
        print(f"RESULT: FAIL ({len(FAILURES)} failing): {', '.join(FAILURES)}")
        return 1
    print("RESULT: PASS — live-graph skill background: live competitor/intel assembly + scored, "
          "flag-gated dispatch (corpus default / grounded live), A8 preliminary on thin context (P5-A1/A2/A8)")
    return 0


if __name__ == "__main__":
    sys.exit(main())

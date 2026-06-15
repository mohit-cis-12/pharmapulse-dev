"""P5-B5 acceptance — the onboarding draft store: generate → review → approve → live (no auto-publish).

Proves a competition_groups draft can be added, listed, and APPROVED (promoting it to live
feed_competition_groups rows), that REJECT discards without promoting, that an unsupported kind is
refused, and that nothing reaches the live table before approval. Throwaway ZZDR feed; self-cleaning.

    docker compose -p pharmaci_staging run --rm --no-deps api python tests/test_config_drafts.py
"""
from __future__ import annotations

import sys

from sqlalchemy import func, select, text

from app import config_drafts
from app.database import SessionLocal
from app.models.feed_config import FeedCompetitionGroup
from app.models.therapy_area import TherapyArea

FAILURES: list[str] = []
_FEED = "ZZDR"


def check(name: str, cond: bool, detail: str = "") -> None:
    print(f"  [{'PASS' if cond else 'FAIL'}] {name}" + (f"  ({detail})" if detail else ""))
    if not cond:
        FAILURES.append(name)


def _live_groups(db) -> int:
    return db.execute(select(func.count()).select_from(FeedCompetitionGroup)
                      .where(FeedCompetitionGroup.feed_key == _FEED)).scalar_one()


def main() -> int:
    db = SessionLocal()
    try:
        db.add(TherapyArea(key=_FEED, label="ZZ drafts", position=924, enabled=False))
        db.commit()

        payload = [
            {"group_no": 1, "name": "Key competitors", "members": ["Acme", "Beta"]},
            {"group_no": 2, "name": "Large pharma", "members": ["Novo Nordisk"]},
            {"group_no": 3, "name": "Emerging", "members": []},
            {"group_no": 4, "name": "Adjacent", "members": []},
        ]
        did = config_drafts.add_draft(db, _FEED, "competition_groups", payload,
                                      confidence=1.0, provenance="sponsor_data")
        db.commit()

        drafts = config_drafts.list_drafts(db, _FEED)
        check("draft listed with status 'draft'",
              len(drafts) == 1 and drafts[0].status == "draft" and drafts[0].provenance == "sponsor_data", "")
        check("nothing live before approval", _live_groups(db) == 0, str(_live_groups(db)))

        # ── approve → promote to feed_competition_groups ──
        res = config_drafts.approve_draft(db, did)
        db.commit()
        check("approve promotes 4 groups to live", res["promoted"] == 4 and _live_groups(db) == 4, str(res))
        g1 = db.execute(select(FeedCompetitionGroup).where(FeedCompetitionGroup.feed_key == _FEED,
                        FeedCompetitionGroup.group_no == 1)).scalar_one()
        check("promoted group 1 has the draft's members + name",
              list(g1.companies) == ["Acme", "Beta"] and g1.name == "Key competitors", str(g1.companies))
        check("approved draft is no longer 'draft'",
              config_drafts.list_drafts(db, _FEED, status="approved")[0].id == did, "")

        # ── approve is idempotent-guarded (already approved) ──
        try:
            config_drafts.approve_draft(db, did)
            check("re-approving an approved draft is refused", False, "")
        except ValueError:
            check("re-approving an approved draft is refused", True, "")

        # ── reject a second draft → discards, no promotion ──
        did2 = config_drafts.add_draft(db, _FEED, "competition_groups",
                                       [{"group_no": 1, "name": "X", "members": ["Z"]}])
        db.commit()
        live_before = _live_groups(db)
        config_drafts.reject_draft(db, did2)
        db.commit()
        check("reject discards without promoting",
              config_drafts.list_drafts(db, _FEED, status="rejected")[0].id == did2
              and _live_groups(db) == live_before, "")

        # ── unsupported kind refused ──
        did3 = config_drafts.add_draft(db, _FEED, "keyword_rules", [{"slug": "x"}])
        db.commit()
        try:
            config_drafts.approve_draft(db, did3)
            check("unsupported kind refused", False, "")
        except config_drafts.UnsupportedKind:
            check("unsupported kind refused (UnsupportedKind)", True, "")
        db.rollback()
    finally:
        db.execute(text("DELETE FROM config_drafts WHERE indication_key = :k"), {"k": _FEED})
        db.execute(text("DELETE FROM feed_competition_groups WHERE feed_key = :k"), {"k": _FEED})
        db.execute(text("DELETE FROM therapy_areas WHERE key = :k"), {"k": _FEED})
        db.commit()
        db.close()

    print()
    if FAILURES:
        print(f"RESULT: FAIL ({len(FAILURES)} failing): {', '.join(FAILURES)}")
        return 1
    print("RESULT: PASS — config_drafts store: add/list, approve promotes competition_groups to live "
          "(nothing live before approval), reject discards, unsupported kind refused (P5-B5)")
    return 0


if __name__ == "__main__":
    sys.exit(main())

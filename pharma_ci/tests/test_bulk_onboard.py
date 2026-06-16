"""P5-D acceptance — bulk onboarding through the onboarding engine (failure-isolated, dry-run-safe).

Proves bulk_onboard: dry-run reports without writing; --apply creates each registry row (draft) and
activates it (draft→backfilling + enabled), enqueuing the backfill (mocked); one bad spec is recorded
as an error without breaking the batch; an already-live indication is skipped (idempotent). Throwaway
ZZBULK* indications; self-cleaning.

    docker compose -p pharmaci_staging run --rm --no-deps api python tests/test_bulk_onboard.py
"""
from __future__ import annotations

import sys

from sqlalchemy import select, text

from app import onboarding
from app.database import SessionLocal
from app.models.therapy_area import TherapyArea
from scripts.bulk_onboard import bulk_onboard
from workers import onboarding_tasks as OT

FAILURES: list[str] = []
_A, _B, _LIVE = "ZZBULK1", "ZZBULK2", "ZZBULKLIVE"


def check(name: str, cond: bool, detail: str = "") -> None:
    print(f"  [{'PASS' if cond else 'FAIL'}] {name}" + (f"  ({detail})" if detail else ""))
    if not cond:
        FAILURES.append(name)


def main() -> int:
    db = SessionLocal()
    orig_enqueue = OT.onboarding_backfill.apply_async
    OT.onboarding_backfill.apply_async = lambda *a, **k: None  # don't hit CT.gov in the test
    try:
        # a pre-existing LIVE indication (should be skipped) + a fresh one
        db.add(TherapyArea(key=_LIVE, label="live", position=850, enabled=True, onboarding_status="live"))
        db.commit()

        specs = [{"key": _A, "label": "ZZ Bulk One", "ct_gov_query": "zzbulk1 OR zb1"},
                 {"key": _B, "label": "ZZ Bulk Two"},
                 {"key": _LIVE, "label": "already live"},
                 {"key": "", "label": "no key"}]  # the bad spec

        # ── dry-run: reports, no writes ──
        dry = bulk_onboard(db, specs, dry_run=True)
        check("dry-run writes nothing (ZZBULK1 still absent)",
              db.execute(select(TherapyArea).where(TherapyArea.key == _A)).scalar_one_or_none() is None, "")
        check("dry-run reports would_onboard for the new ones",
              sum(1 for r in dry["results"] if r.get("action") == "would_onboard") == 2, str(dry["results"]))
        check("dry-run skips the already-live indication",
              any(r.get("action") == "skipped" and r["key"] == _LIVE for r in dry["results"]), "")

        # ── apply: create + activate, failure-isolated ──
        res = bulk_onboard(db, specs, dry_run=False)
        check("apply onboarded the 2 new indications (backfilling)", res["onboarded"] == 2, str(res))
        check("apply isolated the bad (keyless) spec as an error", res["errors"] >= 1, str(res["errors"]))
        check("ZZBULK1 is now backfilling + enabled + query set",
              (lambda t: t is not None and t.onboarding_status == "backfilling" and t.enabled
               and t.ct_gov_query == "zzbulk1 OR zb1")(
                  db.execute(select(TherapyArea).where(TherapyArea.key == _A)).scalar_one_or_none()), "")
        check("the already-live indication was skipped, not re-activated",
              any(r.get("action") == "skipped" and r["key"] == _LIVE for r in res["results"]), "")

        # ── idempotent: re-running skips the now-backfilling ones ──
        res2 = bulk_onboard(db, [{"key": _A}], dry_run=False)
        check("re-onboarding a backfilling indication is skipped (idempotent)",
              res2["results"][0].get("action") == "skipped", str(res2["results"]))
    finally:
        OT.onboarding_backfill.apply_async = orig_enqueue
        db.execute(text("DELETE FROM therapy_areas WHERE key LIKE 'ZZBULK%'"))
        db.commit()
        db.close()

    print()
    if FAILURES:
        print(f"RESULT: FAIL ({len(FAILURES)} failing): {', '.join(FAILURES)}")
        return 1
    print("RESULT: PASS — bulk onboarding: dry-run-safe, per-indication activate (draft→backfilling), "
          "failure-isolated, live-skip idempotent (P5-D)")
    return 0


if __name__ == "__main__":
    sys.exit(main())

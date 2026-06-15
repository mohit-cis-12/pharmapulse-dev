"""P5-C3 acceptance — the onboarding state machine (guarded transitions + rollback).

Proves the happy path (draft→activating→backfilling→live→paused→live→archived), the rollback
(failed→draft), same-state no-op idempotence, and that invalid edges / unknown states / unknown feeds
raise — so a half-completed activation can never leave an indication in an illegal state. Throwaway
ZZONB feed; self-cleaning.

    docker compose -p pharmaci_staging run --rm --no-deps api python tests/test_onboarding_state_machine.py
"""
from __future__ import annotations

import sys

from sqlalchemy import text

from app import onboarding as OB
from app.database import SessionLocal
from app.models.therapy_area import TherapyArea

FAILURES: list[str] = []
_FEED = "ZZONB"


def check(name: str, cond: bool, detail: str = "") -> None:
    print(f"  [{'PASS' if cond else 'FAIL'}] {name}" + (f"  ({detail})" if detail else ""))
    if not cond:
        FAILURES.append(name)


def _raises(fn, exc):
    try:
        fn()
        return False
    except exc:
        return True
    except Exception:  # noqa: BLE001
        return False


def main() -> int:
    db = SessionLocal()
    try:
        db.add(TherapyArea(key=_FEED, label="ZZ onboard", position=930, enabled=False,
                           onboarding_status="draft"))
        db.commit()

        # ── happy path ──
        path = ["activating", "backfilling", "live", "paused", "live", "archived"]
        ok = True
        for to in path:
            try:
                OB.transition(db, _FEED, to)
            except Exception as e:  # noqa: BLE001
                ok = False
                check(f"transition → {to}", False, str(e))
                break
        db.commit()
        check("happy path draft→activating→backfilling→live→paused→live→archived",
              ok and OB.current_status(db, _FEED) == "archived", OB.current_status(db, _FEED))

        # ── same-state no-op ──
        check("same-state transition is an idempotent no-op",
              OB.transition(db, _FEED, "archived") == "archived", "")

        # ── invalid edge raises (live↛draft directly) ──
        db.execute(text("UPDATE therapy_areas SET onboarding_status='live' WHERE key=:k"), {"k": _FEED})
        db.commit()
        check("invalid edge live→draft raises InvalidTransition",
              _raises(lambda: OB.transition(db, _FEED, "draft"), OB.InvalidTransition), "")
        check("unknown state raises", _raises(lambda: OB.transition(db, _FEED, "bogus"), OB.InvalidTransition), "")
        db.rollback()

        # ── rollback: failed → draft ──
        db.execute(text("UPDATE therapy_areas SET onboarding_status='failed' WHERE key=:k"), {"k": _FEED})
        db.commit()
        check("rollback returns failed → draft",
              OB.rollback(db, _FEED) == "draft" and OB.current_status(db, _FEED) == "draft", "")
        db.commit()

        # ── unknown feed raises ──
        check("unknown feed raises UnknownFeed",
              _raises(lambda: OB.transition(db, "ZZNOPE_OB", "activating"), OB.UnknownFeed), "")

        # ── can_transition table ──
        check("can_transition: draft→activating yes, activating→live no",
              OB.can_transition("draft", "activating") and not OB.can_transition("activating", "live"), "")
    finally:
        db.execute(text("DELETE FROM therapy_areas WHERE key = :k"), {"k": _FEED})
        db.commit()
        db.close()

    print()
    if FAILURES:
        print(f"RESULT: FAIL ({len(FAILURES)} failing): {', '.join(FAILURES)}")
        return 1
    print("RESULT: PASS — onboarding state machine: guarded transitions, same-state no-op, invalid "
          "edges/states/feeds rejected, failed→draft rollback (P5-C3)")
    return 0


if __name__ == "__main__":
    sys.exit(main())

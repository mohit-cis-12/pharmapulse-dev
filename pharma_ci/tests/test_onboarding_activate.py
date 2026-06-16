"""P5-C4/C5 acceptance — activate (enable + draft→backfilling) + immediate backfill (→ live / failed).

* **activate (C4)** — from draft: enables the feed, sets ct_gov_query, lands in ``backfilling``;
  rejects activation from a non-draft state; a mid-activation failure leaves ``failed`` (never half-live).
* **onboarding_backfill (C5)** — runs sync_indication (mocked) then transitions ``backfilling → live``;
  on a sync failure transitions ``→ failed`` (recoverable), never raising.

Throwaway ZZACT feed; self-cleaning.
    docker compose -p pharmaci_staging run --rm --no-deps api python tests/test_onboarding_activate.py
"""
from __future__ import annotations

import sys

from sqlalchemy import select, text

import app.clinicaltrials_landscape as CL
from app import onboarding as OB
from app.database import SessionLocal
from app.models.therapy_area import TherapyArea
from workers import onboarding_tasks as OT

FAILURES: list[str] = []
_FEED = "ZZACT"


def check(name: str, cond: bool, detail: str = "") -> None:
    print(f"  [{'PASS' if cond else 'FAIL'}] {name}" + (f"  ({detail})" if detail else ""))
    if not cond:
        FAILURES.append(name)


def _set_state(db, state):
    db.execute(text("UPDATE therapy_areas SET onboarding_status=:s WHERE key=:k"), {"s": state, "k": _FEED})
    db.commit()


def main() -> int:
    db = SessionLocal()
    try:
        db.add(TherapyArea(key=_FEED, label="ZZ activate", position=925, enabled=False,
                           onboarding_status="draft"))
        db.commit()

        # ── C4: activate from draft ──
        state = OB.activate(db, _FEED, ct_gov_query="cancer OR tumor")
        db.commit()
        ta = db.execute(select(TherapyArea).where(TherapyArea.key == _FEED)).scalar_one()
        check("activate: draft → backfilling", state == "backfilling" and ta.onboarding_status == "backfilling", "")
        check("activate: feed enabled + ct_gov_query set",
              ta.enabled is True and ta.ct_gov_query == "cancer OR tumor", str((ta.enabled, ta.ct_gov_query)))

        # ── C4: activate rejects from a non-draft state ──
        try:
            OB.activate(db, _FEED)  # currently backfilling
            check("activate from non-draft rejected", False, "no raise")
        except OB.InvalidTransition:
            check("activate from non-draft rejected", True, "")

        # ── C5: backfill success → live (sync mocked) ──
        _set_state(db, "backfilling")
        orig = CL.sync_indication
        CL.sync_indication = lambda db, key, max_results=200: {"trials": 5, "catalysts": 1}
        try:
            res = OT.onboarding_backfill(_FEED)
        finally:
            CL.sync_indication = orig
        check("backfill success → live", res["status"] == "live" and OB.current_status(db, _FEED) == "live",
              str(res))

        # ── C5: backfill failure → failed (recoverable) ──
        _set_state(db, "backfilling")
        def _boom(db, key, max_results=200):
            raise RuntimeError("ctgov down")
        CL.sync_indication = _boom
        try:
            res2 = OT.onboarding_backfill(_FEED)
        finally:
            CL.sync_indication = orig
        check("backfill failure → failed (never raises)",
              res2["status"] == "failed" and OB.current_status(db, _FEED) == "failed", str(res2))

        # ── rollback then re-activate (retry path) ──
        OB.rollback(db, _FEED)
        db.commit()
        check("failed → rollback → draft, then activate works again",
              OB.current_status(db, _FEED) == "draft" and OB.activate(db, _FEED) == "backfilling", "")
        db.commit()

        # ── re-sync (live convenience, the /resync endpoint): running the same backfill on a LIVE
        #    indication keeps it live on success (live→live no-op) and CANNOT knock it to 'failed' on a
        #    sync error (live→failed is not a valid edge → swallowed). This is the safety guarantee the
        #    /therapy-areas/{key}/resync endpoint relies on to refresh a live feed without risk. ──
        _set_state(db, "live")
        CL.sync_indication = lambda db, key, max_results=200: {"trials": 7}
        try:
            rs_ok = OT.onboarding_backfill(_FEED)
        finally:
            CL.sync_indication = orig
        check("re-sync of live: success keeps it live (no-op)",
              rs_ok["status"] == "live" and OB.current_status(db, _FEED) == "live", str(rs_ok))

        _set_state(db, "live")
        CL.sync_indication = _boom
        try:
            rs_fail = OT.onboarding_backfill(_FEED)
        finally:
            CL.sync_indication = orig
        check("re-sync of live: a sync FAILURE leaves it LIVE (never knocked to failed)",
              OB.current_status(db, _FEED) == "live", str(rs_fail))

        # ── DECOUPLING: the scheduled chord/landscape sync writes sync-health to last_synced_at, NOT
        #    onboarding_status. A sync FAILURE must leave the lifecycle state untouched (it used to stamp
        #    the legacy 'error', clobbering a live indication's status + the re-sync gate). ──
        from workers import intelligence_tasks as IT
        _set_state(db, "live")
        CL.sync_indication = _boom
        try:
            so = IT.sync_one_indication(_FEED)
        finally:
            CL.sync_indication = orig
        db.expire_all()
        check("scheduled sync failure does NOT clobber onboarding_status (stays live)",
              "error" in so and OB.current_status(db, _FEED) == "live", str(so))
    finally:
        db.execute(text("DELETE FROM therapy_areas WHERE key = :k"), {"k": _FEED})
        db.commit()
        db.close()

    print()
    if FAILURES:
        print(f"RESULT: FAIL ({len(FAILURES)} failing): {', '.join(FAILURES)}")
        return 1
    print("RESULT: PASS — onboarding activate (draft→backfilling + enable + query, non-draft rejected) "
          "+ immediate backfill (→live / →failed recoverable) + retry via rollback + live re-sync safety "
          "(success no-op / failure stays live) (P5-C4/C5)")
    return 0


if __name__ == "__main__":
    sys.exit(main())

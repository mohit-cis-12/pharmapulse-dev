"""P4-B1/B2/B4/B5/B8 acceptance — the parallel-sync chord tasks + flag-gated cutover.

* **sync_one_indication (B4)** — own session, returns the outcome as DATA: ``{key, trials,...}`` on
  success, ``{key, error}`` on failure (never raises → can't abort the chord/neighbors).
* **finalize_sync (B3/B5)** — runs run_global_passes ONCE (spied) + tallies ok/errored from the group.
* **_due_sync_specs (B6×B7)** — builds ``[(due_key, tier_cap)]`` over a back-dated tiered feed set.
* **sync_landscape flag dispatch (B1)** — OFF → serial sync_all; ON → chord branch (empty-due path,
  no broker needed).
* **dispatch_sync_backfill (B8)** — self-gates off when use_sync_chord is off.

    docker compose -p pharmaci_staging run --rm --no-deps api python tests/test_sync_chord.py
"""
from __future__ import annotations

import sys
from datetime import datetime, timedelta, timezone

from sqlalchemy import text

import app.clinicaltrials_landscape as CL
from app.config import settings
from app.database import SessionLocal
from app.models.therapy_area import TherapyArea
from workers import intelligence_tasks as IT

FAILURES: list[str] = []
_PREFIX = "ZZCHORD"


def check(name: str, cond: bool, detail: str = "") -> None:
    print(f"  [{'PASS' if cond else 'FAIL'}] {name}" + (f"  ({detail})" if detail else ""))
    if not cond:
        FAILURES.append(name)


def main() -> int:
    now = datetime(2026, 6, 15, 12, 0, 0, tzinfo=timezone.utc)
    orig_si = CL.sync_indication

    # ── B4: sync_one_indication isolation (success + failure as data) ──
    CL.sync_indication = lambda db, key, max_results=200: {"trials": 7, "catalysts": 2}
    ok = IT.sync_one_indication("MASH", 200)
    check("sync_one_indication success → {key, trials, catalysts}",
          ok == {"key": "MASH", "trials": 7, "catalysts": 2}, str(ok))

    def _boom(db, key, max_results=200):
        raise RuntimeError("ctgov 500")
    CL.sync_indication = _boom
    err = IT.sync_one_indication(f"{_PREFIX}X", 200)
    CL.sync_indication = orig_si
    check("sync_one_indication failure → {key, error} (never raises)",
          err.get("key") == f"{_PREFIX}X" and "error" in err, str(err))

    # ── B3/B5: finalize_sync runs global passes once + tallies ──
    orig_rgp = CL.run_global_passes
    calls = {"n": 0}
    CL.run_global_passes = lambda db, results=None: calls.__setitem__("n", calls["n"] + 1) or {"ran": True}
    fin = IT.finalize_sync([{"key": "A", "trials": 1}, {"key": "B", "error": "x"}, {"key": "C", "trials": 0}])
    CL.run_global_passes = orig_rgp
    check("finalize_sync calls run_global_passes exactly once", calls["n"] == 1, str(calls))
    check("finalize_sync tallies ok=2, errored=[B]",
          fin["ok"] == 2 and fin["errored"] == ["B"] and fin["indications"] == 3, str(fin))

    # ── B6×B7: _due_sync_specs ──
    db = SessionLocal()
    # Relative to REAL now, not the frozen `now` above. _due_sync_specs -> select_due_sync
    # takes no `now` override, so it always compares against datetime.now(). Back-dating
    # from a hardcoded date makes this assertion rot with the calendar: once real time is
    # more than the longtail cadence (7d) past that date, BOTH fixtures read as due and
    # the test fails for a reason that has nothing to do with the code under test.
    _real_now = datetime.now(timezone.utc)
    feeds = {f"{_PREFIX}H": ("hot", _real_now - timedelta(days=2)),       # due, cap 400
             f"{_PREFIX}L": ("longtail", _real_now - timedelta(days=2))}  # not due (cadence 7d)
    try:
        pos = 940
        for key, (tier, last) in feeds.items():
            ta = TherapyArea(key=key, label=key, position=pos, enabled=True, activity_tier=tier)
            ta.last_synced_at = last
            db.add(ta)
            pos += 1
        db.commit()
        specs = {k: cap for k, cap in IT._due_sync_specs(db) if k.startswith(_PREFIX)}
        check("_due_sync_specs: only due hot feed, capped at 400",
              specs == {f"{_PREFIX}H": 400}, str(specs))
    finally:
        db.execute(text("DELETE FROM therapy_areas WHERE key LIKE :p"), {"p": f"{_PREFIX}%"})
        db.commit()
        db.close()

    # ── B1: flag dispatch ──
    original = settings.use_sync_chord
    sync_all_called = {"n": 0}
    CL.sync_all = lambda db, max_results=200: sync_all_called.__setitem__("n", 1) or {"serial": True}
    try:
        settings.use_sync_chord = False
        r_off = IT.sync_landscape(200)
        check("flag OFF → serial sync_all path", sync_all_called["n"] == 1 and r_off == {"serial": True}, str(r_off))

        # flag ON with nothing due → chord branch returns dispatched:0 (fires finalize, no group/broker)
        orig_specs = IT._due_sync_specs
        orig_fin_apply = IT.finalize_sync.apply_async
        IT._due_sync_specs = lambda db: []
        IT.finalize_sync.apply_async = lambda *a, **k: None
        settings.use_sync_chord = True
        r_on = IT.sync_landscape(200)
        IT._due_sync_specs = orig_specs
        IT.finalize_sync.apply_async = orig_fin_apply
        check("flag ON (nothing due) → chord mode, dispatched 0",
              r_on == {"mode": "chord", "dispatched": 0}, str(r_on))

        # B8 self-gates off when chord off
        settings.use_sync_chord = False
        bf = IT.dispatch_sync_backfill()
        check("dispatch_sync_backfill self-gates off when use_sync_chord off",
              bf.get("enqueued") == 0 and "skipped" in bf, str(bf))
    finally:
        settings.use_sync_chord = original

    print()
    if FAILURES:
        print(f"RESULT: FAIL ({len(FAILURES)} failing): {', '.join(FAILURES)}")
        return 1
    print("RESULT: PASS — parallel-sync chord: per-task isolation (B4), finalize once-per-cycle + tally "
          "(B3/B5), due×cap specs (B6/B7), flag dispatch (B1), backfill self-gate (B8) (P4-B)")
    return 0


if __name__ == "__main__":
    sys.exit(main())

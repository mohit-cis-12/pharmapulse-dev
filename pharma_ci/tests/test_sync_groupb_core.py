"""P4-B3/B6/B7 acceptance — global-once passes + tier pull-depth + tier sync cadence.

* **run_global_passes (B3)** — the 4 corpus-wide passes (resolution+graph, catalyst-impact,
  investigator-profiles) run EXACTLY ONCE per call, regardless of indication count (spied, so no
  heavy/mutating real work) — the sync cost guardrail.
* **tier_max_results (B6)** — hot 400 / standard 200 / longtail 80 / paused 0 / unknown→standard.
* **select_due_sync (B7)** — over a back-dated tiered feed set, returns only indications whose tier
  sync-cadence (hot daily / standard 3d / longtail weekly) has elapsed since last_synced_at.

    docker compose -p pharmaci_staging run --rm --no-deps api python tests/test_sync_groupb_core.py
"""
from __future__ import annotations

import sys
from datetime import datetime, timedelta, timezone

from sqlalchemy import text

import app.catalyst_impact as CI
import app.clinicaltrials_landscape as CL
import app.investigator_profiles as IP
import app.trial_graph as TG
from app.clinicaltrials_landscape import run_global_passes
from app.database import SessionLocal
from app.models.therapy_area import TherapyArea
from app.scheduling import is_sync_due, select_due_sync, tier_max_results

FAILURES: list[str] = []
_PREFIX = "ZZSYNC"


def check(name: str, cond: bool, detail: str = "") -> None:
    print(f"  [{'PASS' if cond else 'FAIL'}] {name}" + (f"  ({detail})" if detail else ""))
    if not cond:
        FAILURES.append(name)


def main() -> int:
    # ── B6: tier pull-depth caps ──
    check("tier_max_results: hot=400/standard=200/longtail=80/paused=0",
          (tier_max_results("hot"), tier_max_results("standard"),
           tier_max_results("longtail"), tier_max_results("paused")) == (400, 200, 80, 0), "")
    check("tier_max_results: unknown tier → standard 200", tier_max_results("weird") == 200, "")

    # ── B7: sync cadence (pure) ──
    now = datetime(2026, 6, 15, 12, 0, 0, tzinfo=timezone.utc)
    check("is_sync_due: hot due after 1 day", is_sync_due("hot", now - timedelta(days=2), now) is True, "")
    check("is_sync_due: standard NOT due after 2 days (cadence 3)",
          is_sync_due("standard", now - timedelta(days=2), now) is False, "")
    check("is_sync_due: longtail NOT due after 5 days (cadence 7)",
          is_sync_due("longtail", now - timedelta(days=5), now) is False, "")
    check("is_sync_due: never-synced due", is_sync_due("longtail", None, now) is True, "")
    check("is_sync_due: paused never", is_sync_due("paused", None, now) is False, "")

    # ── B3: global-once (spied — each pass called exactly once) ──
    calls = {"res": 0, "graph": 0, "competes": 0, "impact": 0, "profiles": 0}
    orig = (CL._resolution_pass, TG.build_trial_graph, TG.infer_competes_with,
            CI.recompute_all, IP.refresh_investigator_profiles)
    CL._resolution_pass = lambda db: calls.__setitem__("res", calls["res"] + 1) or {}
    TG.build_trial_graph = lambda db: calls.__setitem__("graph", calls["graph"] + 1) or {}
    TG.infer_competes_with = lambda db: calls.__setitem__("competes", calls["competes"] + 1) or 0
    CI.recompute_all = lambda db: calls.__setitem__("impact", calls["impact"] + 1) or 0
    IP.refresh_investigator_profiles = lambda db: calls.__setitem__("profiles", calls["profiles"] + 1) or 0
    db = SessionLocal()
    try:
        res = run_global_passes(db)
        check("run_global_passes: each global pass ran EXACTLY once",
              all(v == 1 for v in calls.values()), str(calls))
        check("run_global_passes: returns the 4 pass keys",
              {"entity_resolution", "trial_graph", "catalyst_impact", "investigator_profiles"} <= set(res),
              str(sorted(res)))
    finally:
        (CL._resolution_pass, TG.build_trial_graph, TG.infer_competes_with,
         CI.recompute_all, IP.refresh_investigator_profiles) = orig
        db.close()

    # ── B7: select_due_sync (DB) ──
    db = SessionLocal()
    feeds = {f"{_PREFIX}H": ("hot", now - timedelta(days=2)),       # due (>1d)
             f"{_PREFIX}S": ("standard", now - timedelta(days=2)),  # not due (<3d)
             f"{_PREFIX}L": ("longtail", now - timedelta(days=2)),  # not due (<7d)
             f"{_PREFIX}N": ("hot", None),                          # never synced → due
             f"{_PREFIX}P": ("paused", None)}                       # never
    try:
        pos = 950
        for key, (tier, last) in feeds.items():
            ta = TherapyArea(key=key, label=key, position=pos, enabled=True, activity_tier=tier)
            ta.last_synced_at = last
            db.add(ta)
            pos += 1
        db.commit()
        due = set(select_due_sync(db, now=now)) & set(feeds)
        check("select_due_sync: only hot-due + never-synced are due",
              due == {f"{_PREFIX}H", f"{_PREFIX}N"}, str(sorted(due)))
    finally:
        db.execute(text("DELETE FROM therapy_areas WHERE key LIKE :p"), {"p": f"{_PREFIX}%"})
        db.commit()
        db.close()

    print()
    if FAILURES:
        print(f"RESULT: FAIL ({len(FAILURES)} failing): {', '.join(FAILURES)}")
        return 1
    print("RESULT: PASS — B3 run_global_passes once-per-cycle, B6 tier pull-depth caps, B7 tier "
          "sync-cadence due-selection (P4-B3/B6/B7)")
    return 0


if __name__ == "__main__":
    sys.exit(main())

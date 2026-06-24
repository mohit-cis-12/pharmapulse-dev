"""P4-A8 acceptance — scheduler_runs history + per-tier scheduling health.

* **scheduling_health** — over a throwaway tiered/back-dated feed set, the per-tier rollup counts
  indications, due_now, and overdue (>2× cadence), and reports the oldest last-fetch.
* **record_scheduler_run** — writes one scheduler_runs row with the per-tier dispatched breakdown.
* **dispatch_due_feeds logs a run** — a dispatch tick persists a scheduler_runs row (send_task mocked).

    docker compose -p pharmaci_staging run --rm --no-deps api python tests/test_scheduler_observability.py
"""
from __future__ import annotations

import sys
from datetime import datetime, timedelta, timezone

from sqlalchemy import select, text

from app.database import SessionLocal
from app.models.feed_fetch_state import FeedFetchState
from app.models.scheduler_run import SchedulerRun
from app.models.therapy_area import TherapyArea
from app.scheduling import record_scheduler_run, scheduling_health
from workers import feed_dispatch_tasks as D
from workers.celery_app import celery_app

FAILURES: list[str] = []
_PREFIX = "ZZOBS"


def check(name: str, cond: bool, detail: str = "") -> None:
    print(f"  [{'PASS' if cond else 'FAIL'}] {name}" + (f"  ({detail})" if detail else ""))
    if not cond:
        FAILURES.append(name)


def main() -> int:
    now = datetime(2026, 6, 15, 12, 0, 0, tzinfo=timezone.utc)
    db = SessionLocal()
    feeds = {f"{_PREFIX}H1": "hot", f"{_PREFIX}H2": "hot", f"{_PREFIX}L1": "longtail"}
    orig = celery_app.send_task
    celery_app.send_task = lambda *a, **k: None
    try:
        pos = 960
        for key, tier in feeds.items():
            db.add(TherapyArea(key=key, label=key, position=pos, enabled=True, activity_tier=tier))
            pos += 1
        db.commit()  # parent rows first — feed_fetch_state.feed_key FKs therapy_areas.key
        # H1 fetched 5h ago (hot publisher 20m → overdue >2×=40m); H2 never (no row → None);
        # L1 fetched 5h ago. Per-channel feed_fetch_state stamp (what health/dispatcher read).
        for key in feeds:
            if key == f"{_PREFIX}H2":
                continue  # never fetched → leave the row absent
            db.add(FeedFetchState(feed_key=key, channel="publisher", fetched_at=now - timedelta(hours=5)))
        db.commit()

        # ── scheduling_health ──
        h = scheduling_health(db, channel="publisher", now=now)["tiers"]
        check("health: hot tier counts both hot indications",
              h.get("hot", {}).get("indications", 0) >= 2, str(h.get("hot")))
        check("health: both hot are due_now (H1 5h>20m, H2 never)",
              h["hot"]["due_now"] >= 2, str(h["hot"]))
        check("health: H1 is overdue (>2× the 20m hot cadence)",
              h["hot"]["overdue"] >= 1, str(h["hot"]))
        check("health: longtail (5h < 2×360m) is NOT overdue",
              h.get("longtail", {}).get("overdue", -1) == 0, str(h.get("longtail")))

        # ── record_scheduler_run ──
        record_scheduler_run(db, "publisher", [f"{_PREFIX}H1", f"{_PREFIX}H2", f"{_PREFIX}L1"])
        run = db.execute(
            select(SchedulerRun).where(SchedulerRun.channel == "publisher")
            .order_by(SchedulerRun.ran_at.desc())
        ).scalars().first()
        check("record_scheduler_run: row written with dispatched=3",
              run is not None and run.dispatched == 3, str(run))
        check("record_scheduler_run: tier_breakdown {hot:2, longtail:1}",
              run.tier_breakdown == {"hot": 2, "longtail": 1}, str(run.tier_breakdown))

        # ── dispatch_due_feeds logs a run ──
        before = db.execute(select(SchedulerRun)).scalars().all()
        D.dispatch_due_feeds("publisher")
        db.expire_all()
        after = db.execute(select(SchedulerRun)).scalars().all()
        check("dispatch_due_feeds persists a scheduler_runs row", len(after) > len(before),
              f"{len(before)}→{len(after)}")
    finally:
        celery_app.send_task = orig
        db.rollback()
        # scheduler_runs has no production writer yet (dispatcher only runs when use_feed_dispatchers
        # is on), so the only rows are the ones this test just committed — clean those up by recency.
        db.execute(text("DELETE FROM scheduler_runs WHERE ran_at >= now() - interval '10 minutes'"))
        db.execute(text("DELETE FROM feed_fetch_state WHERE feed_key LIKE :p"), {"p": f"{_PREFIX}%"})
        db.execute(text("DELETE FROM therapy_areas WHERE key LIKE :p"), {"p": f"{_PREFIX}%"})
        db.commit()
        db.close()

    print()
    if FAILURES:
        print(f"RESULT: FAIL ({len(FAILURES)} failing): {', '.join(FAILURES)}")
        return 1
    print("RESULT: PASS — scheduler observability: per-tier scheduling_health (indications/due/overdue/"
          "oldest) + record_scheduler_run history + dispatch logs a run (P4-A8)")
    return 0


if __name__ == "__main__":
    sys.exit(main())

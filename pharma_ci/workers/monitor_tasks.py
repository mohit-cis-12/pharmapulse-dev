"""Celery task for user-defined monitors (slice 3.1 — P022-S001 / P038-S001).

* ``evaluate_due_monitors`` — hourly sweep: re-run every active monitor whose
  cadence is due (hourly: every sweep; 6h / daily: when ``last_run_at`` is old
  enough or never set) through ``app.monitors.evaluate``.

Scheduled from ``workers.celery_app`` beat (minute=15); also callable on-demand.
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone

from workers.celery_app import celery_app

logger = logging.getLogger(__name__)

# cadence -> minimum age of last_run_at before the monitor is due again.
# Hourly has no floor (the sweep itself is hourly). The 6h/daily floors are
# shaved by 5 minutes so beat jitter never slips a monitor a whole sweep.
_CADENCE_MIN_AGE = {
    "hourly": timedelta(0),
    "6h": timedelta(hours=6) - timedelta(minutes=5),
    "daily": timedelta(hours=24) - timedelta(minutes=5),
}


def _is_due(monitor, now: datetime) -> bool:
    if monitor.last_run_at is None:
        return True
    min_age = _CADENCE_MIN_AGE.get(monitor.cadence, _CADENCE_MIN_AGE["6h"])
    return (now - monitor.last_run_at) >= min_age


@celery_app.task(name="workers.monitor_tasks.evaluate_due_monitors")
def evaluate_due_monitors() -> dict:
    """Evaluate every due active monitor. Best-effort per monitor — one bad
    monitor (deleted schema field, broken filter) never blocks the rest."""
    from sqlalchemy import select

    from app.database import SessionLocal
    from app.models.monitors import Monitor
    from app.monitors import evaluate

    now = datetime.now(timezone.utc)
    evaluated = 0
    skipped = 0
    errors = 0
    events = 0
    with SessionLocal() as db:
        monitors = db.execute(
            select(Monitor)
            .where(Monitor.status == "active")
            .order_by(Monitor.last_run_at.asc().nullsfirst())
        ).scalars().all()
        for m in monitors:
            if not _is_due(m, now):
                skipped += 1
                continue
            try:
                res = evaluate(db, m)
                evaluated += 1
                events += len(res["added"]) + len(res["removed"]) + len(res["field_changes"])
            except Exception as exc:  # noqa: BLE001
                db.rollback()
                errors += 1
                logger.warning("monitor %s (%s) failed: %s", m.id, m.name, exc)
    result = {
        "monitors": len(monitors),
        "evaluated": evaluated,
        "skipped": skipped,
        "errors": errors,
        "events": events,
    }
    logger.info("evaluate_due_monitors done: %s", result)
    return result

"""Celery task for user-defined monitors (slice 3.1 — P022-S001 / P038-S001).

* ``evaluate_due_monitors`` — hourly sweep: re-run every active monitor whose
  cadence is due (hourly: every sweep; 6h / daily: when ``last_run_at`` is old
  enough or never set) through ``app.monitors.evaluate``.

Scheduled from ``workers.celery_app`` beat (minute=15); also callable on-demand.
"""
from __future__ import annotations

from app import feature_flags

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

# P4-C2 per-tier minimum re-run floor (hours) layered on top of the monitor's own cadence.
_MONITOR_TIER_FLOOR_HOURS = {"hot": 0, "standard": 6, "longtail": 24}
_TIER_ORDER = {"hot": 0, "standard": 1, "longtail": 2, "paused": 3}


def _monitor_indications(monitor) -> set[str]:
    """The indication keys a monitor is scoped to — every ``indication`` predicate value in its
    filter tree (uppercased). Empty when the monitor isn't indication-scoped. Robust to filter shape."""
    out: set[str] = set()

    def walk(node):
        if isinstance(node, dict):
            if node.get("field") == "indication":
                v = node.get("value")
                for x in (v if isinstance(v, list) else [v]):
                    if x:
                        out.add(str(x).upper())
            for child in (node.get("children") or []):
                walk(child)
        elif isinstance(node, list):
            for x in node:
                walk(x)

    try:
        walk(monitor.filter or {})
    except Exception:  # noqa: BLE001 — a malformed filter just means "no tier scope" (→ hot)
        pass
    return out


def _monitor_tier(monitor, tiers: dict[str, str]) -> str:
    """A monitor's effective tier = the FASTEST tier among its scoped indications; a monitor with no
    indication scope is 'hot' (never floored)."""
    inds = _monitor_indications(monitor)
    if not inds:
        return "hot"
    return min((tiers.get(i, "standard") for i in inds), key=lambda t: _TIER_ORDER.get(t, 1))


def _is_due(monitor, now: datetime, tiers: dict[str, str] | None = None) -> bool:
    if monitor.last_run_at is None:
        return True
    min_age = _CADENCE_MIN_AGE.get(monitor.cadence, _CADENCE_MIN_AGE["6h"])
    if tiers is not None:  # P4-C2: layer the tier floor on top of the cadence floor
        floor = timedelta(hours=_MONITOR_TIER_FLOOR_HOURS.get(_monitor_tier(monitor, tiers), 0))
        if floor > min_age:
            min_age = floor
    return (now - monitor.last_run_at) >= min_age


@celery_app.task(name="workers.monitor_tasks.evaluate_due_monitors")
def evaluate_due_monitors() -> dict:
    """Evaluate every due active monitor. Best-effort per monitor — one bad
    monitor (deleted schema field, broken filter) never blocks the rest."""
    from sqlalchemy import select

    from app.config import settings
    from app.database import SessionLocal
    from app.models.monitors import Monitor
    from app.monitors import evaluate
    from app.scheduling import tier_map

    now = datetime.now(timezone.utc)
    evaluated = 0
    skipped = 0
    skipped_deprecated = 0
    errors = 0
    events = 0
    with SessionLocal() as db:
        from app.indications import get_enabled_keys
        live_keys = {k.upper() for k in get_enabled_keys(db)}  # deprecation off-switch (cached)
        tiers = tier_map(db) if feature_flags.flag('tier_monitor_cadence') else None  # P4-C2
        monitors = db.execute(
            select(Monitor)
            .where(Monitor.status == "active")
            .order_by(Monitor.last_run_at.asc().nullsfirst())
        ).scalars().all()
        for m in monitors:
            # a monitor scoped SOLELY to retired/disabled indications is the engine off-switch's concern
            # too — stop re-emitting its events (a global / multi-scope monitor keeps running).
            inds = _monitor_indications(m)
            if inds and not (inds & live_keys):
                skipped_deprecated += 1
                continue
            if not _is_due(m, now, tiers):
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
        "skipped_deprecated": skipped_deprecated,
        "errors": errors,
        "events": events,
    }
    logger.info("evaluate_due_monitors done: %s", result)
    return result

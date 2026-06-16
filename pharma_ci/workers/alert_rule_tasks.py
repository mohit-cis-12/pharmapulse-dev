"""Celery tasks for the unified alert rule engine (slice 3.2 — P039-S001/S012).

* ``sweep_alert_rules``   — hourly: evaluate every enabled rule against its
  source's new candidates; immediate rules fire pending-review Alerts,
  digest rules accumulate into ``alert_digest_items``.
* ``flush_alert_digests`` — daily 07:00 UTC: roll each rule's pending items
  into one digest Alert (the anti-fatigue posture: one clean roll-up a day).

Scheduled from ``workers.celery_app`` beat (minute=25 / 07:00); both are also
callable on-demand via the admin API hooks (POST /alert-rules/sweep,
POST /alert-rules/flush-digest). Per-rule isolation lives inside the engine
(``app.alert_rules.sweep``) — one bad rule never blocks the rest.
"""
from __future__ import annotations

import logging

from workers.celery_app import celery_app

logger = logging.getLogger(__name__)


@celery_app.task(name="workers.alert_rule_tasks.sweep_alert_rules")
def sweep_alert_rules() -> dict:
    """Hourly sweep: fire immediate rules, queue digest rules."""
    from app.alert_rules import sweep
    from app.database import SessionLocal

    with SessionLocal() as db:
        result = sweep(db)
    logger.info("sweep_alert_rules done: %s", result)
    return result


@celery_app.task(name="workers.alert_rule_tasks.flush_alert_digests")
def flush_alert_digests() -> dict:
    """Daily flush: one pending-review digest Alert per rule with items."""
    from app.alert_rules import flush_digest
    from app.database import SessionLocal

    with SessionLocal() as db:
        result = flush_digest(db)
    logger.info("flush_alert_digests done: %s", result)
    return result

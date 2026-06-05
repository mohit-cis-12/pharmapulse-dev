"""Celery task — hourly source-health monitor.

Detects newly-broken (and recovered) sources and alerts via email/Slack on the
transition. See ``app.monitoring.run_health_check``.
"""
from __future__ import annotations

import logging

from app.database import SessionLocal
from app.monitoring import run_health_check
from workers.celery_app import celery_app

logger = logging.getLogger(__name__)


@celery_app.task(name="workers.health_tasks.check_source_health")
def check_source_health() -> dict:
    with SessionLocal() as db:
        result = run_health_check(db, notify=True)
    logger.info("check_source_health: %s", result)
    return result

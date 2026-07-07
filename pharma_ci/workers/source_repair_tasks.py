"""Celery task — weekly automated source-URL repair.

Finds failed/degraded sources, web-searches (Brave) for a replacement URL when
a company's page has moved, verifies with a cheap local-LLM check, and either
auto-applies high-confidence fixes or flags the rest via the same health-alert
channel as the hourly monitor. See `app.source_repair.run_source_repair`.
"""
from __future__ import annotations

import logging

from app.database import SessionLocal
from app.source_repair import run_source_repair
from workers.celery_app import celery_app

logger = logging.getLogger(__name__)


@celery_app.task(name="workers.source_repair_tasks.repair_unhealthy_sources")
def repair_unhealthy_sources() -> dict:
    with SessionLocal() as db:
        result = run_source_repair(db, notify=True)
    logger.info("repair_unhealthy_sources: %s", result)
    return result

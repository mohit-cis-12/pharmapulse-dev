"""Celery tasks for the Tier-2 intelligence layer.

* ``sync_landscape``    — pull CT.gov trials → landscape_trials + readout catalysts.
* ``refresh_catalysts`` — LLM-extract dated catalysts from recent corpus articles.
* ``detect_signals``    — run the change detectors → signals.

Scheduled from ``workers.celery_app`` beat; also callable on-demand from the API.
"""
from __future__ import annotations

import logging

from workers.celery_app import celery_app

logger = logging.getLogger(__name__)


@celery_app.task(name="workers.intelligence_tasks.sync_landscape")
def sync_landscape(max_results: int = 200) -> dict:
    """Sync the competitive landscape from ClinicalTrials.gov."""
    from app.clinicaltrials_landscape import sync_all
    from app.database import SessionLocal

    with SessionLocal() as db:
        result = sync_all(db, max_results=max_results)
    logger.info("sync_landscape done: %s", result)
    return result


@celery_app.task(name="workers.intelligence_tasks.refresh_catalysts")
def refresh_catalysts(days: int = 21, limit: int = 120) -> dict:
    """Extract dated catalysts from recent high-priority corpus articles."""
    from app.catalyst_extract import extract_corpus_catalysts
    from app.database import SessionLocal

    with SessionLocal() as db:
        result = extract_corpus_catalysts(db, days=days, limit=limit)
    logger.info("refresh_catalysts done: %s", result)
    return result


@celery_app.task(name="workers.intelligence_tasks.detect_signals")
def detect_signals(days: int = 7) -> dict:
    """Run change detectors over the recent corpus + landscape."""
    from app.database import SessionLocal
    from app.signals import run_detectors

    with SessionLocal() as db:
        result = run_detectors(db, days=days)
    logger.info("detect_signals done: %s", result)
    return result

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


@celery_app.task(name="workers.intelligence_tasks.position_watch")
def position_watch(lead_days: int = 120) -> dict:
    """Ahead-of-time alerting (T3): emit threat signals for upcoming competitor
    catalysts that could shift any tracked 'My Asset' position. Surfaces in the bell."""
    from sqlalchemy import select

    from app.database import SessionLocal
    from app.foresight import emit_position_signals
    from app.models.user import Watchlist

    with SessionLocal() as db:
        rows = db.execute(select(Watchlist.products)).all()
        assets = sorted({a for (prods,) in rows for a in (prods or []) if a})
        if not assets:
            return {"emitted": 0, "assets": []}
        result = emit_position_signals(db, assets, lead_days=lead_days)
    logger.info("position_watch done: %s", result)
    return result


@celery_app.task(name="workers.intelligence_tasks.resolve_forecast_outcomes")
def resolve_forecast_outcomes() -> dict:
    """Weekly outcome resolution for the forecast ledger (P051-S001).

    Labels pending predictions whose subject has since advanced a phase or
    flipped terminal (joining trial_status_history / landscape status AFTER the
    prediction date) and scores their Brier — the track record stays honest
    without anyone clicking resolve.
    """
    from app.database import SessionLocal
    from app.forecast.resolve import resolve_outcomes

    with SessionLocal() as db:
        result = resolve_outcomes(db)
    logger.info("resolve_forecast_outcomes done: %s", result)
    return result


@celery_app.task(name="workers.intelligence_tasks.detect_trial_changes")
def detect_trial_changes(limit: int = 80) -> dict:
    """Pull CT.gov record history for tracked trials and persist graded changes.

    Ongoing capture for Phase 3 — runs over the most-recently-synced trials and
    upserts trial_versions + trial_changes. Best-effort per trial.
    """
    import time

    from sqlalchemy import select

    from app.database import SessionLocal
    from app.models.intelligence import LandscapeTrial
    from app.trial_history import record_changes_for_trial

    total = 0
    ok = 0
    with SessionLocal() as db:
        trials = db.execute(
            select(LandscapeTrial)
            .order_by(LandscapeTrial.last_synced_at.desc().nullslast())
            .limit(limit)
        ).scalars().all()
        for t in trials:
            try:
                total += record_changes_for_trial(
                    db, t.nct_id, indication=t.indication, asset=t.asset,
                    sponsor=t.sponsor_raw, title=t.title, deep=True,
                )
                ok += 1
            except Exception as exc:  # noqa: BLE001
                logger.warning("detect_trial_changes %s failed: %s", t.nct_id, exc)
            time.sleep(0.3)
    result = {"trials_ok": ok, "trials_total": len(trials), "new_changes": total}
    logger.info("detect_trial_changes done: %s", result)
    return result

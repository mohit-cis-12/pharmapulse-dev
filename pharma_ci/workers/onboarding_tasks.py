"""Onboarding backfill (P5-C5) — the immediate landscape sync that makes "live in minutes" true.

On activate (P5-C4) the indication is ``backfilling``; this task runs ONE bounded ``sync_indication``
(reusing the existing CT.gov sync) right away — not waiting for the daily cron — then transitions
``backfilling → live`` on success (or ``→ failed`` so it can be rolled back + retried). News pickup is
automatic on the next P4 dispatcher cycle (the registry-driven fetch reads enabled feeds), so no new
beat entry is added per indication. Runs on the rate-limited ctgov queue.
"""
from __future__ import annotations

import logging

from workers.celery_app import celery_app

logger = logging.getLogger(__name__)


@celery_app.task(name="workers.onboarding_tasks.onboarding_backfill")
def onboarding_backfill(key: str, max_results: int = 200) -> dict:
    """Immediate landscape backfill for a freshly-activated indication; backfilling → live on success."""
    from app import onboarding
    from app.clinicaltrials_landscape import sync_indication
    from app.database import SessionLocal

    with SessionLocal() as db:
        try:
            result = sync_indication(db, key, max_results=max_results)
            # Propagate the freshly-pulled landscape trials into the AUTHORITATIVE trial_indications
            # membership plane (idempotent, coordinator-locked ON CONFLICT DO NOTHING) — otherwise the
            # new indication's trials are absent from every membership-scoped read + fail the zero-diff
            # gate. Best-effort: a propagation hiccup must not abort an otherwise-good backfill.
            try:
                from app.backfill import backfill_trial_indications
                ti = backfill_trial_indications(db, requested_by=f"onboard:{key}")
                result = {**result, "trial_indications_rows": ti.get("rows", 0)}
            except Exception as exc:  # noqa: BLE001
                logger.warning("onboarding_backfill %s: trial_indications propagation skipped: %s", key, exc)
            onboarding.transition(db, key, "live")
            db.commit()
            logger.info("onboarding_backfill %s → live: %s", key, result)
            return {"key": key, "status": "live", **result}
        except Exception as exc:  # noqa: BLE001 — a failed backfill must be recoverable, not fatal
            logger.warning("onboarding_backfill failed for %s: %s", key, exc)
            db.rollback()
            try:
                onboarding.transition(db, key, "failed")
                db.commit()
            except Exception:  # noqa: BLE001
                db.rollback()
            return {"key": key, "status": "failed", "error": str(exc)}

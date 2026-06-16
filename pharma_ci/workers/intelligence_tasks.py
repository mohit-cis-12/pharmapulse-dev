"""Celery tasks for the Tier-2 intelligence layer.

* ``sync_landscape``    — pull CT.gov trials → landscape_trials + readout catalysts.
* ``refresh_catalysts`` — LLM-extract dated catalysts from recent corpus articles.
* ``detect_signals``    — run the change detectors → signals.

Scheduled from ``workers.celery_app`` beat; also callable on-demand from the API.
"""
from __future__ import annotations

from app import feature_flags

import logging

from workers.celery_app import celery_app

logger = logging.getLogger(__name__)


def _due_sync_specs(db) -> list[tuple[str, int]]:
    """P4-B6×B7 — ``[(indication_key, tier_capped_max_results)]`` for the chord header: the DUE
    indications (tier sync-cadence elapsed) each at its tier-scaled CT.gov pull depth."""
    from sqlalchemy import select

    from app.models.therapy_area import TherapyArea
    from app.scheduling import select_due_sync, tier_max_results

    due = select_due_sync(db)
    if not due:
        return []
    tiers = dict(db.execute(
        select(TherapyArea.key, TherapyArea.activity_tier).where(TherapyArea.key.in_(due))
    ).all())
    return [(k, tier_max_results(tiers.get(k))) for k in due]


@celery_app.task(name="workers.intelligence_tasks.sync_one_indication")
def sync_one_indication(key: str, max_results: int = 200) -> dict:
    """P4-B1/B4 — sync ONE indication in its OWN session, returning the outcome as DATA (never an
    exception) so one indication's CT.gov failure can't poison the chord or its neighbors. On error,
    stamps the registry 'error' (visible, never silent) — the same contract as the serial sync_all."""
    from sqlalchemy import text

    from app.clinicaltrials_landscape import sync_indication
    from app.database import SessionLocal

    # P4-F7 CT.gov backpressure: a hard ~12 req/60s ceiling on the shared 'ctgov' scope, so a 3,000-
    # wide chord draining 8-at-a-time never abuses CT.gov (the limiter sleeps when the rate is hit).
    try:
        from crawler.pacing import maybe_macro_pause
        maybe_macro_pause(scope="ctgov")
    except Exception:  # noqa: BLE001 — pacing (Redis) must never break the sync
        pass

    with SessionLocal() as db:
        try:
            return {"key": key, **sync_indication(db, key, max_results=max_results)}
        except Exception as exc:  # noqa: BLE001 — failure is data, not a chord-aborting exception
            logger.warning("sync_one_indication failed for %s: %s", key, exc)
            db.rollback()
            try:
                db.execute(text("UPDATE therapy_areas SET onboarding_status = 'error' WHERE key = :k"),
                           {"k": key.upper()})
                db.commit()
            except Exception:  # noqa: BLE001
                db.rollback()
            return {"key": key, "error": str(exc)}


@celery_app.task(name="workers.intelligence_tasks.finalize_sync")
def finalize_sync(per_indication_results: list | None = None) -> dict:
    """P4-B3/B5 — runs ONCE on chord fan-in: the 4 global-once passes (run_global_passes) over the
    whole freshly-synced landscape, plus a per-indication ok/error tally from the group results
    (each indication already stamped its own registry freshness/error in its task)."""
    from app.clinicaltrials_landscape import run_global_passes
    from app.database import SessionLocal

    results = per_indication_results or []
    ok = sum(1 for r in results if isinstance(r, dict) and "error" not in r)
    errored = [r.get("key") for r in results if isinstance(r, dict) and "error" in r]
    with SessionLocal() as db:
        passes = run_global_passes(db, results)
    summary = {"indications": len(results), "ok": ok, "errored": errored, "global_passes": passes}
    logger.info("finalize_sync done: %s ok / %s total, %s errored", ok, len(results), len(errored))
    return summary


@celery_app.task(name="workers.intelligence_tasks.sync_landscape")
def sync_landscape(max_results: int = 200) -> dict:
    """Sync the competitive landscape from ClinicalTrials.gov.

    P4-B1: when ``use_sync_chord`` is on, fan the DUE indications out as a parallel chord
    (group(sync_one_indication) | finalize_sync) on the rate-limited ctgov queue. Off (default) =
    today's serial in-process ``sync_all``."""
    from app.config import settings
    from app.database import SessionLocal

    if feature_flags.flag('use_sync_chord'):
        from celery import chord, group

        with SessionLocal() as db:
            specs = _due_sync_specs(db)
        if not specs:
            # Nothing due this cycle — still run the global-once passes (cheap, idempotent).
            finalize_sync.apply_async(args=([],))
            return {"mode": "chord", "dispatched": 0}
        header = group(sync_one_indication.s(key, cap) for key, cap in specs)
        chord(header)(finalize_sync.s())
        logger.info("sync_landscape: dispatched chord over %s due indications", len(specs))
        return {"mode": "chord", "dispatched": len(specs)}

    from app.clinicaltrials_landscape import sync_all

    with SessionLocal() as db:
        result = sync_all(db, max_results=max_results)
    logger.info("sync_landscape done: %s", result)
    return result


@celery_app.task(name="workers.intelligence_tasks.dispatch_sync_backfill")
def dispatch_sync_backfill() -> dict:
    """P4-B8 — catch-up sweep: enqueue sync_one_indication for any indication whose sync is > 2× its
    tier cadence behind (fell behind via failures/downtime), jitter-staggered on the ctgov queue. A
    broken indication is caught up rather than abandoned; only runs when the chord path is on."""
    from app.config import settings

    if not feature_flags.flag('use_sync_chord'):
        return {"enqueued": 0, "skipped": "use_sync_chord off"}

    from app.database import SessionLocal
    from app.scheduling import jittered_offset, select_overdue_sync, tier_max_results
    from app.models.therapy_area import TherapyArea
    from sqlalchemy import select

    with SessionLocal() as db:
        overdue = select_overdue_sync(db)
        tiers = dict(db.execute(
            select(TherapyArea.key, TherapyArea.activity_tier).where(TherapyArea.key.in_(overdue))
        ).all()) if overdue else {}
    n = len(overdue)
    for i, key in enumerate(overdue):
        sync_one_indication.apply_async(
            args=(key, tier_max_results(tiers.get(key))),
            countdown=jittered_offset(i, n, 1800.0),  # spread over 30 min
        )
    logger.info("dispatch_sync_backfill: enqueued %s overdue indications", n)
    return {"enqueued": n, "keys": overdue}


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

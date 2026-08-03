"""Forecast API — base-rate priors / the transparent reference class (P1).

* ``GET  /forecast/priors``        — the grounded reference class for a stage +
  therapy area + mechanism (+ biomarker): next-transition odds, LOA, the TA
  benchmark, biomarker uplift, a synthesized anchor, and what we've observed in
  our own coverage. Every number cites its source.
* ``GET  /forecast/priors/table``  — the raw seeded priors (full transparency).
* ``POST /forecast/priors/seed``   — (re)seed the literature constants (admin).

Read endpoints are open to any signed-in user; seeding mutates and is admin-gated.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import get_db
from app.dependencies import get_current_user, require_admin, require_section
from app.forecast.priors import reference_class, seed_priors
from app.forecast.track_record import backtest, resolve_pending, scorecard
from app.models.forecast import ForecastPrior, Prediction

router = APIRouter(prefix="/forecast", tags=["forecast"], dependencies=[Depends(require_section("intelligence"))])


@router.get("/priors")
def get_priors(
    phase: int = Query(default=3, ge=1, le=4, description="Current phase (1–4)"),
    indication: str | None = Query(default=None, description="Therapy-area key"),
    moa: str | None = Query(default=None, description="Mechanism class (optional)"),
    biomarker: bool = Query(default=False, description="Uses a selection biomarker?"),
    db: Session = Depends(get_db),
    _user=Depends(get_current_user)) -> dict:
    """The grounded base-rate reference class for an asset's stage + context."""
    return reference_class(db, phase_rank=phase, indication=indication, moa=moa, biomarker=biomarker)


@router.get("/class-readthrough/{asset}")
def class_readthrough_ep(
    asset: str,
    db: Session = Depends(get_db),
    _user=Depends(get_current_user),
) -> dict:
    """Class-conditioned read-through for an asset's MoA class (T1, SPOT-style)."""
    from app.forecast.readthrough import class_readthrough
    from app.prediction import _resolve_subject

    subj = _resolve_subject(db, "asset", asset)
    rt = class_readthrough(db, subj)
    return rt or {"moa_class": None, "note": "No mechanism class resolved for this asset."}


@router.get("/priors/table")
def priors_table(
    db: Session = Depends(get_db),
    _user=Depends(get_current_user),
) -> dict:
    """The raw seeded priors — for transparency / the reference-class panel."""
    rows = db.execute(
        select(ForecastPrior).order_by(ForecastPrior.kind, ForecastPrior.phase_rank, ForecastPrior.scope)
    ).scalars().all()
    return {
        "priors": [
            {
                "prior_key": r.prior_key, "kind": r.kind, "label": r.label, "p": r.p,
                "phase_rank": r.phase_rank, "scope": r.scope, "n": r.n,
                "source": r.source, "citation": r.citation,
            }
            for r in rows
        ],
    }


@router.post("/priors/seed")
def seed(
    db: Session = Depends(get_db),
    _admin=Depends(require_admin),
) -> dict:
    """(Re)seed the literature constants — idempotent; never clobbers calibrated rows."""
    added = seed_priors(db)
    return {"ok": True, "added": added}


# ── Track record (P4) — the self-scoring calibration loop ────────────────────────
@router.get("/track-record")
def track_record(
    db: Session = Depends(get_db),
    _user=Depends(get_current_user),
) -> dict:
    """Brier score, skill vs baseline, and the reliability diagram."""
    return scorecard(db)


@router.get("/predictions")
def list_predictions(
    status: str | None = Query(default=None, description="pending | resolved"),
    kind: str | None = Query(default=None, description="live | backtest"),
    limit: int = Query(default=50, ge=1, le=200),
    db: Session = Depends(get_db),
    _user=Depends(get_current_user),
) -> dict:
    """The forecast ledger — recent predictions, optionally filtered."""
    stmt = select(Prediction).order_by(Prediction.created_at.desc())
    if status:
        stmt = stmt.where(Prediction.resolution_status == status)
    if kind:
        stmt = stmt.where(Prediction.kind == kind)
    rows = db.execute(stmt.limit(limit)).scalars().all()
    return {
        "predictions": [
            {
                "id": str(r.id), "kind": r.kind, "subject_value": r.subject_value,
                "asset": r.asset, "indication": r.indication, "phase_rank": r.phase_rank,
                "question": r.question, "horizon": r.horizon, "probability": r.probability,
                "base_rate": r.base_rate, "confidence": r.confidence,
                "resolution_status": r.resolution_status, "outcome": r.outcome,
                "outcome_label": r.outcome_label, "brier": r.brier,
                "created_at": r.created_at.isoformat() if r.created_at else None,
                "resolves_on": r.resolves_on.isoformat() if r.resolves_on else None,
            }
            for r in rows
        ],
    }


@router.post("/backtest")
def run_backtest(
    limit: int = Query(default=500, ge=10, le=2000),
    db: Session = Depends(get_db),
    _admin=Depends(require_admin),
) -> dict:
    """Bootstrap the reliability curve from trials with a resolved status (admin)."""
    return {"ok": True, **backtest(db, limit=limit)}


@router.post("/resolve")
def run_resolve(
    db: Session = Depends(get_db),
    _admin=Depends(require_admin),
) -> dict:
    """Resolve live predictions whose outcome has since landed (admin)."""
    return {"ok": True, **resolve_pending(db)}


@router.post("/resolve-outcomes")
def run_resolve_outcomes(
    db: Session = Depends(get_db),
    _admin=Depends(require_admin),
) -> dict:
    """Status-history-grounded outcome resolution (admin; also weekly from beat).

    Labels pending ledger rows by joining ``trial_status_history`` / the live
    landscape status strictly AFTER each prediction's date — advanced (1) vs
    terminated/withdrawn/suspended (0) — and scores their Brier.
    """
    from app.forecast.resolve import resolve_outcomes

    return {"ok": True, **resolve_outcomes(db)}


@router.post("/predictions/{prediction_id}/resolve")
def resolve_one(
    prediction_id: str,
    outcome: int = Query(..., ge=0, le=1, description="1 = the predicted event happened, 0 = not"),
    db: Session = Depends(get_db),
    user=Depends(require_admin),
) -> dict:
    """Analyst-in-the-loop (T4): manually set a prediction's outcome → scores Brier.

    Admin-only, matching every sibling resolve/train/backtest route on this router. It
    was the one that required just a login, and it writes ground truth -- a wrong call
    here silently degrades the calibration the whole forecast surface is scored on.
    """
    from app.events import resolve_prediction_manual

    return resolve_prediction_manual(db, prediction_id, outcome, user)


@router.get("/predictions/pending")
def pending_predictions(
    limit: int = Query(default=20, ge=1, le=100),
    db: Session = Depends(get_db),
    _user=Depends(get_current_user),
) -> dict:
    """Live predictions still awaiting an outcome — for the analyst resolve list."""
    from app.models.forecast import Prediction

    rows = db.execute(
        select(Prediction).where(Prediction.resolution_status == "pending", Prediction.kind == "live")
        .order_by(Prediction.created_at.desc()).limit(limit)
    ).scalars().all()
    return {"predictions": [{
        "id": str(r.id), "subject_value": r.subject_value, "question": r.question,
        "probability": r.probability, "horizon": r.horizon,
        "created_at": r.created_at.isoformat() if r.created_at else None,
    } for r in rows]}


# ── Trained outcome model (P3) ───────────────────────────────────────────────────
@router.post("/train")
def train_model(
    backend: str = Query(default="logistic", pattern="^(logistic|torch)$"),
    db: Session = Depends(get_db),
    _admin=Depends(require_admin),
) -> dict:
    """Train/retrain the outcome model on tracked-trial data (admin).

    ``backend=logistic`` (default, numpy, always available) or ``backend=torch``
    (the PyTorch MLP — only if torch is installed in the image).
    """
    from app.forecast.model import train_outcome_model

    return {"ok": True, **train_outcome_model(db, backend=backend)}


@router.get("/model")
def model_info(
    db: Session = Depends(get_db),
    _user=Depends(get_current_user),
) -> dict:
    """Trained-model status + training metrics (n, Brier, accuracy) + active backend."""
    from app.forecast.model import active_backend, get_outcome_model

    m = get_outcome_model(db)
    return {"trained": m.is_trained, "active_backend": active_backend(db),
            **(getattr(m, "meta", {}) or {})}


# ── Historical corpus (AACT-style, free CT.gov pull) ─────────────────────────────
@router.post("/historical/sync")
def historical_sync(
    max_trials: int = Query(default=3000, ge=100, le=10000),
    db: Session = Depends(get_db),
    _admin=Depends(require_admin),
) -> dict:
    """Pull a broad representative sample of CT.gov trials for training (admin)."""
    from app.forecast.aact import sync_historical

    return {"ok": True, **sync_historical(db, max_trials=max_trials)}


@router.get("/historical/stats")
def historical_stats_ep(
    db: Session = Depends(get_db),
    _user=Depends(get_current_user),
) -> dict:
    """How many historical trials are loaded, by phase + status."""
    from app.forecast.aact import historical_stats

    return historical_stats(db)

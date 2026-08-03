"""Prediction API — the grounded foresight engine (P2).

* ``POST /predict``                              — forecast any subject.
* ``GET  /forecast/entity/{entity_type}/{name}`` — convenience for entity pages;
  defaults MY ASSETS to the caller's saved list (like /synthesis). Lives under
  /forecast rather than /entities to avoid the entities router's greedy
  ``{entity_value:path}`` catch-all.

Both are open to any signed-in user (read-only reasoning; no mutation).
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.database import get_db
from app.dependencies import get_current_user, require_section
from app.prediction import predict

router = APIRouter(tags=["forecast"], dependencies=[Depends(require_section("intelligence"))])


class PredictRequest(BaseModel):
    subject_type: str = Field(default="asset", description="asset | molecule | product | company | trial")
    subject_value: str
    question: str | None = None
    my_assets: list[str] = Field(default_factory=list)
    days: int = 120
    biomarker: bool = False


@router.post("/predict")
def make_prediction(
    body: PredictRequest,
    db: Session = Depends(get_db),
    user=Depends(get_current_user),
) -> dict:
    """Grounded, calibrated forecast for the requested subject.

    A grounded result is logged to the forecast ledger (P4) so it can later be
    scored against the real outcome — building the public track record.
    """
    result = predict(
        db,
        subject_type=body.subject_type,
        subject_value=body.subject_value,
        question=body.question,
        my_assets=body.my_assets,
        days=body.days,
        biomarker=body.biomarker,
    )
    try:
        from app.forecast.track_record import persist_prediction

        persist_prediction(db, result, created_by=getattr(user, "id", None))
    except Exception:  # noqa: BLE001 — logging the forecast must never fail the response
        pass
    return result


@router.get("/forecast/entity/{entity_type}/{name}")
def entity_forecast(
    entity_type: str,
    name: str,
    days: int = Query(default=120, ge=7, le=365),
    db: Session = Depends(get_db),
    user=Depends(get_current_user),
) -> dict:
    """Forecast for one entity; MY ASSETS defaults to the caller's saved list."""
    from app.api.watchlist import get_user_assets

    try:
        my_assets = get_user_assets(db, user.id)
    except Exception:  # noqa: BLE001
        my_assets = []
    return predict(
        db, subject_type=entity_type, subject_value=name, my_assets=my_assets, days=days
    )

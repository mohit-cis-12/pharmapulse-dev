"""Signals API (Tier-2 B3) — the 'what changed' feed.

  GET  /signals         — ranked recent change signals (filterable)
  POST /signals/detect  — run the change detectors now (admin)
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import get_db
from app.dependencies import get_current_user, require_admin, require_section
from app.entitlements import get_visible_indications
from app.models.intelligence import Signal
from app.scope_gateway import scope_clause

router = APIRouter(prefix="/signals", tags=["signals"], dependencies=[Depends(require_section("intelligence"))])


class SignalItem(BaseModel):
    id: str
    signal_type: str
    entity_type: str | None
    entity_value: str | None
    asset: str | None
    indication: str | None
    score: float
    title: str
    why: str | None
    url: str | None
    detected_at: datetime | None


@router.get("", response_model=list[SignalItem])
def list_signals(
    indication: str | None = Query(default=None),
    signal_type: str | None = Query(default=None),
    days: int = Query(default=30, ge=1, le=180),
    min_score: float = Query(default=0.0, ge=0.0),
    limit: int = Query(default=100, ge=1, le=500),
    db: Session = Depends(get_db),
    _user=Depends(get_current_user),
    visible=Depends(get_visible_indications)) -> list[SignalItem]:
    cutoff = datetime.now(timezone.utc) - timedelta(days=days)
    conds = [Signal.detected_at >= cutoff, Signal.score >= min_score]
    # Entitlement first: an explicit ?indication= can only narrow this, never widen it.
    clause = scope_clause("Signal", visible)
    if clause is not None:
        conds.append(clause)
    if indication and indication.upper() != "ALL":
        conds.append(Signal.indication == indication.upper())
    if signal_type and signal_type != "all":
        conds.append(Signal.signal_type == signal_type)
    rows = list(
        db.execute(
            select(Signal)
            .where(*conds)
            .order_by(Signal.score.desc(), Signal.detected_at.desc())
            .limit(limit)
        ).scalars()
    )
    return [
        SignalItem(
            id=str(s.id),
            signal_type=s.signal_type,
            entity_type=s.entity_type,
            entity_value=s.entity_value,
            asset=s.asset,
            indication=s.indication,
            score=s.score,
            title=s.title,
            why=s.why,
            url=s.url,
            detected_at=s.detected_at,
        )
        for s in rows
    ]


@router.post("/detect")
def detect(
    days: int = Query(default=7, ge=1, le=90),
    db: Session = Depends(get_db),
    _admin=Depends(require_admin),
) -> dict:
    """Run all change detectors over the recent window (admin)."""
    from app.signals import run_detectors

    result = run_detectors(db, days=days)
    return {"ok": True, **result}

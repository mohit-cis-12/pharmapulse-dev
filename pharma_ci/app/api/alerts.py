"""Alerts API — list and inspect generated alerts."""
from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.database import get_db
from app.models.alert import Alert, AlertStatus, AlertType
from app.models.enrichment import ArticleAIAnalysis
from app.schemas.alert import AlertList, AlertRead

router = APIRouter(prefix="/alerts", tags=["alerts"])


@router.get("", response_model=AlertList)
def list_alerts(
    db: Session = Depends(get_db),
    status: AlertStatus | None = Query(default=None),
    alert_type: AlertType | None = Query(default=None),
    indication: str | None = Query(
        default=None, description="Filter by AI-tagged indication (MASH / AUD / ALD)"
    ),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
) -> AlertList:
    """Return a paginated, filterable list of alerts, newest first."""
    filters = []
    if status is not None:
        filters.append(Alert.status == status)
    if alert_type is not None:
        filters.append(Alert.alert_type == alert_type)

    count_stmt = select(func.count()).select_from(Alert)
    rows_stmt = select(Alert)
    if indication:
        # Indication lives on the article's AI analysis — join it in.
        join_on = ArticleAIAnalysis.article_id == Alert.article_id
        count_stmt = count_stmt.join(ArticleAIAnalysis, join_on)
        rows_stmt = rows_stmt.join(ArticleAIAnalysis, join_on)
        filters.append(ArticleAIAnalysis.indications.any(indication))

    total = db.execute(count_stmt.where(*filters)).scalar_one()

    rows = (
        db.execute(
            rows_stmt.where(*filters)
            .order_by(Alert.created_at.desc())
            .limit(limit)
            .offset(offset)
        )
        .scalars()
        .all()
    )

    return AlertList(
        total=total,
        limit=limit,
        offset=offset,
        items=[AlertRead.model_validate(r) for r in rows],
    )


@router.get("/{alert_id}", response_model=AlertRead)
def get_alert(alert_id: uuid.UUID, db: Session = Depends(get_db)) -> AlertRead:
    """Return a single alert."""
    alert = db.get(Alert, alert_id)
    if alert is None:
        raise HTTPException(status_code=404, detail="Alert not found")
    return AlertRead.model_validate(alert)

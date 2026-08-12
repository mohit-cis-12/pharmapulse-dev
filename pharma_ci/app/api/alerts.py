"""Alerts API — list and inspect generated alerts."""
from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.database import get_db
from app.dependencies import require_section
from app.entitlements import ALL, get_visible_indications
from app.models.alert import Alert, AlertStatus, AlertType
from app.models.enrichment import ArticleAIAnalysis
from app.schemas.alert import AlertList, AlertRead
from app.scope_gateway import scope_clause

router = APIRouter(prefix="/alerts", tags=["alerts"], dependencies=[Depends(require_section("pipeline"))])


@router.get("", response_model=AlertList)
def list_alerts(
    db: Session = Depends(get_db),
    visible=Depends(get_visible_indications),
    status: AlertStatus | None = Query(default=None),
    alert_type: AlertType | None = Query(default=None),
    indication: str | None = Query(
        default=None, description="Filter by AI-tagged indication key"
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

    art_clause = scope_clause("ArticleAIAnalysis", visible)  # gateway rule; None for ALL
    if art_clause is not None:
        # Tenant scope (mechanism #1). Alert.article_id is nullable — rule-engine alerts
        # (monitor hits, catalyst slips, digests) have no source article and no indication
        # column to filter on, so they pass through; article-backed alerts are scoped by the
        # backing analysis via the gateway's content_indications clause, applied through a
        # subquery (NOT a join, to avoid a double-join with the optional `indication` param
        # and to keep the count/rows predicate identical). Appended to `filters`, which both
        # count_stmt and rows_stmt share.
        filters.append(
            or_(
                Alert.article_id.is_(None),
                Alert.article_id.in_(
                    select(ArticleAIAnalysis.article_id).where(art_clause)
                ),
            )
        )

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
def get_alert(
    alert_id: uuid.UUID,
    db: Session = Depends(get_db),
    visible=Depends(get_visible_indications),
) -> AlertRead:
    """Return a single alert. Scoped: a tenant user may read an article-backed alert
    only if the backing analysis's content_indications overlaps its entitlement — a
    miss returns 404 (not 403) so the endpoint is not an alert-id existence oracle.
    Article-less rule-engine alerts pass through, consistent with list_alerts. No-op
    for platform-internal/admin (``visible is ALL``)."""
    alert = db.get(Alert, alert_id)
    if alert is None:
        raise HTTPException(status_code=404, detail="Alert not found")
    if visible is not ALL and alert.article_id is not None:
        tags = db.execute(
            select(ArticleAIAnalysis.content_indications).where(
                ArticleAIAnalysis.article_id == alert.article_id
            )
        ).scalar_one_or_none()
        if not (set(tags or []) & set(visible)):
            raise HTTPException(status_code=404, detail="Alert not found")
    return AlertRead.model_validate(alert)

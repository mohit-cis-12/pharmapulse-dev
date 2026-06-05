"""Notification center — a lightweight 'what needs your attention' feed.

Composes two existing signals of attention into one badge + dropdown list:
  * alerts awaiting review (the review queue depth), and
  * recent high-value change signals (the Tier-2 'what changed' engine).

Read-only; cheap enough to poll from the top-nav bell.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.database import get_db
from app.dependencies import get_current_user
from app.models.alert import Alert, AlertStatus
from app.models.intelligence import Signal

router = APIRouter(prefix="/notifications", tags=["notifications"])

_SIGNAL_DAYS = 14
_SIGNAL_MIN_SCORE = 3.5


class NotificationItem(BaseModel):
    kind: str  # "review" | "signal"
    title: str
    subtitle: str | None = None
    score: float | None = None
    url: str | None = None
    at: datetime | None = None


class NotificationsResponse(BaseModel):
    badge: int
    pending_review: int
    signal_count: int
    items: list[NotificationItem]


@router.get("", response_model=NotificationsResponse)
def get_notifications(
    limit: int = Query(default=15, ge=1, le=50),
    db: Session = Depends(get_db),
    _user=Depends(get_current_user),
) -> NotificationsResponse:
    pending = db.execute(
        select(func.count(Alert.id)).where(Alert.status == AlertStatus.pending_review)
    ).scalar_one()

    cutoff = datetime.now(timezone.utc) - timedelta(days=_SIGNAL_DAYS)
    signals = list(
        db.execute(
            select(Signal)
            .where(Signal.detected_at >= cutoff, Signal.score >= _SIGNAL_MIN_SCORE)
            .order_by(Signal.score.desc(), Signal.detected_at.desc())
            .limit(limit)
        ).scalars()
    )
    signal_total = db.execute(
        select(func.count(Signal.id)).where(
            Signal.detected_at >= cutoff, Signal.score >= _SIGNAL_MIN_SCORE
        )
    ).scalar_one()

    items: list[NotificationItem] = []
    if pending:
        items.append(
            NotificationItem(
                kind="review",
                title=f"{pending} alert{'s' if pending != 1 else ''} awaiting review",
                subtitle="Open the review queue to approve or edit",
            )
        )
    for s in signals:
        items.append(
            NotificationItem(
                kind="signal",
                title=s.title,
                subtitle=s.why or (s.indication or None),
                score=s.score,
                url=s.url,
                at=s.detected_at,
            )
        )

    return NotificationsResponse(
        badge=int(pending) + int(signal_total),
        pending_review=int(pending),
        signal_count=int(signal_total),
        items=items[:limit + 1],
    )

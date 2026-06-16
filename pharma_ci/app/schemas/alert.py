"""Pydantic schemas for alerts and the human review queue."""
from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict

from app.models.alert import AlertStatus, AlertType, ReviewActionType
from app.models.enrichment import Priority


class AlertRead(BaseModel):
    """An alert as returned by the API."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    # None for rule-engine alerts (no source article).
    article_id: uuid.UUID | None = None
    alert_type: AlertType | None = None
    subject: str | None = None
    body_text: str | None = None
    body_html: str | None = None
    status: AlertStatus
    confidence_threshold_passed: bool = False
    approved_by: uuid.UUID | None = None
    approved_at: datetime | None = None
    sent_at: datetime | None = None
    created_at: datetime


class AlertList(BaseModel):
    """Paginated list of alerts."""

    total: int
    limit: int
    offset: int
    items: list[AlertRead]


class ReviewQueueItem(BaseModel):
    """An alert awaiting review, enriched with its article context."""

    alert: AlertRead
    article_title: str | None = None
    article_url: str | None = None
    article_published_at: datetime | None = None
    # Indications the AI tagged (MASH / AUD / ALD) — drives the review sections.
    indications: list[str] | None = None
    priority: Priority | None = None
    priority_score: int | None = None
    summary: str | None = None
    competitive_implications: str | None = None
    recommended_action: str | None = None
    # Set when a skill rendered a branded .docx for this alert's article
    # (download via GET /articles/{article_id}/alert/docx).
    skill_id: str | None = None
    has_docx: bool = False


class ReviewQueueList(BaseModel):
    """Paginated review queue."""

    total: int
    limit: int
    offset: int
    items: list[ReviewQueueItem]


class ReviewActionCreate(BaseModel):
    """Body for POST /review/{alert_id}/action."""

    action: ReviewActionType
    notes: str | None = None
    user_id: uuid.UUID | None = None
    # Optional edited subject/body when action == 'edit'.
    edited_subject: str | None = None
    edited_body: str | None = None


class ReviewActionResult(BaseModel):
    """Outcome of a review action."""

    alert_id: uuid.UUID
    action: ReviewActionType
    new_alert_status: AlertStatus
    review_action_id: uuid.UUID
    # Populated on 'approve' — what happened with the email delivery attempt.
    email_detail: str | None = None

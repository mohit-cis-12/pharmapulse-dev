"""Pydantic schemas for alerts and the human review queue."""
from __future__ import annotations

import uuid
from datetime import date, datetime

from pydantic import BaseModel, ConfigDict, Field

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


class AlertDraftCreate(BaseModel):
    """Body for POST /alerts — an agent- or analyst-authored alert draft.

    Deliberately small. Everything that decides WHO receives this and WHETHER it can be
    sent is set server-side and is not accepted from the caller — see the route.
    """

    article_id: uuid.UUID
    subject: str = Field(min_length=1)
    body_text: str = Field(min_length=1)
    #: Leave null unless you mean it. `_deliver_alert` computes the HTML part from
    #: body_text when this is null, so a non-null value here makes a later `edit` action
    #: (which writes body_text only) ship stale HTML.
    body_html: str | None = None
    #: Free-text provenance, stamped onto the audit row. e.g. which run authored it.
    notes: str | None = None


class AlertCandidate(BaseModel):
    """One nominated article, with the full reasoning attached.

    Everything here exists so a human can answer "why that one?" and "why not this
    one?" without opening the database. An unexplained nomination is unusable.
    """

    article_id: uuid.UUID
    title: str | None = None
    url: str | None = None
    feed_key: str

    tier: str                       # auto | review | log
    nominators: list[str] = []      # which independent signals fired
    reasons: list[str] = []         # why it reached this tier
    blockers: list[str] = []        # what stopped it reaching a higher one
    vetoes: list[str] = []          # hard exclusions, if any
    explain: str                    # the one-line human summary

    event_type: str | None = None
    priority_score: int = 0

    #: The analysis's own "so what" line. This is the single most useful field for
    #: judging alert-worthiness by reading rather than by score, so it travels with
    #: every row and not just with nominated ones.
    so_what: str | None = None
    source: str | None = None
    source_tier: int = 3
    #: False = a surfacing-only row (roughly half the table). An analyst never reads
    #: these, so the reading list excludes them by default.
    is_content: bool = True
    #: An alert already exists for this article. Drafting a second one is a duplicate
    #: send to a real client, so this is a hard stop, not a hint.
    already_alerted: bool = False

    published_at: datetime | None = None
    scraped_at: datetime | None = None
    #: today | yesterday | older | undated — staleness the analyst can see at a glance.
    day_bucket: str = "undated"


class AlertCandidateList(BaseModel):
    """The poll response. Designed so the empty case is cheap and unambiguous."""

    feed_key: str
    #: The local date this run is labelled with. The scan is NOT day-shaped (see
    #: agent_nominate and A1 §2) — this is the label the document will carry.
    local_date: date
    tz: str
    #: The watermark actually applied, echoed so a run is reproducible.
    since: datetime
    scanned: int
    counts: dict[str, int] = {}     # per-tier totals over everything scanned
    #: Rows dropped because they are surfacing-only (``is_content = false``). Reported
    #: rather than silently discarded — on this data it is about half of everything
    #: scanned, which is far too large a cut to leave invisible.
    excluded_non_content: int = 0
    candidates: list[AlertCandidate] = []
    #: True when the scan hit its safety cap — the caller must not read a short list
    #: as "nothing else happened".
    cap_reached: bool = False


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

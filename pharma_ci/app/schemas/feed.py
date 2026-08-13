"""Schemas for the reader-facing news feed (Home + per-indication feed)."""
from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel

from app.models.enrichment import Priority


class RelatedArticle(BaseModel):
    """A related article in a duplicate cluster — the primary, or one of its
    "also reported by" duplicates."""

    article_id: uuid.UUID
    title: str
    source_name: str | None = None
    url: str
    published_at: datetime | None = None
    similarity_score: float | None = None


class TrialChangeField(BaseModel):
    """One graded field-level CT.gov change (status / dates / enrollment / sites /
    …) carried inline on a feed item so the row can show the EXACT delta."""

    field: str
    old_value: str | None = None
    new_value: str | None = None
    magnitude: str | None = None
    direction: str | None = None
    so_what: str | None = None
    # NB: no `materiality`. `trial_changes.materiality` still exists and still gates which
    # changes surface at all (app/trial_change_feed.py, DEFAULT_MIN_MATERIALITY), but it is no
    # longer sent to the card. It rendered as an "m 95" chip INSIDE the feed row, so leaving it
    # would have kept a 0-100 number on screen — the exact thing removing the badge was for.


class TrialChangeSidecar(BaseModel):
    """The CT.gov version-to-version diff attached to a trial-update feed item:
    the version provenance plus every field that changed in that version bump."""

    nct_id: str
    version_from: int | None = None
    version_to: int | None = None
    version_from_date: str | None = None
    version_to_date: str | None = None
    changes: list[TrialChangeField] = []


class EventCaptureSidecar(BaseModel):
    """CI Scientists Live capture data attached inline to a shipped feed item
    (mirrors TrialChangeSidecar): hero slide + top Q&A + key metrics (04 §4)."""

    event_id: str
    event_type: str
    company: str | None = None
    occurred_at: str | None = None
    slide_count: int = 0
    hero_slide_url: str | None = None
    qa_count: int = 0
    top_qa: list[dict] = []
    metrics: list[dict] = []
    artifact_version: int = 1


class FeedNewsItem(BaseModel):
    """One enriched article as shown in a feed list."""

    article_id: uuid.UUID
    title: str
    headline: str | None = None
    summary: str | None = None
    key_facts: list | dict | None = None
    event_type: str | None = None
    priority: Priority | None = None
    priority_score: int | None = None
    indications: list[str] | None = None
    # Indication provenance (S012): content | feed_prior | manual + confidence,
    # so the UI can flag feed-routing-only (unverified) assignments.
    indication_source: str | None = None
    indication_confidence: float | None = None
    companies: list | dict | None = None
    products: list[str] | None = None
    source_name: str | None = None
    url: str
    published_at: datetime | None = None
    scraped_at: datetime | None = None
    # Feed redesign (Phase 0): the true development date the feed sorts/shows on,
    # the content-type chip, source-trust tier, the "so-what", and whether the
    # topic is the article's subject.
    event_date: datetime | None = None
    content_type: str | None = None
    # Reader-facing category bucket (Press&PR / Regulatory / Science / Conferences
    # leaf) the feed's category filter groups on. NULL = the 'news' fallback bucket.
    feed_category: str | None = None
    source_tier: int | None = None
    so_what: str | None = None
    subject_match: bool | None = None
    is_alert: bool = False
    # Semantic-dedup cluster — the same story reported by other outlets.
    duplicates: list[RelatedArticle] = []
    # For trial-update items born from a CT.gov version bump: the exact
    # field-level diff (status, dates, enrollment, locations, …) with version
    # provenance, so the feed row can render "Recruiting → Terminated",
    # "Primary completion 2026-09 → 2027-03 (slipped 6 mo)", etc. Null for news.
    trial_change: TrialChangeSidecar | None = None
    # For CI Scientists Live event-capture items: inline hero slide + top Q&A +
    # key metrics from the captured call (04 §4). Null for everything else.
    event_capture: EventCaptureSidecar | None = None


class FeedNewsList(BaseModel):
    """A paginated per-indication feed."""

    indication: str
    label: str
    description: str
    total: int
    limit: int
    offset: int
    items: list[FeedNewsItem]


class FeedSummary(BaseModel):
    """One indication's card on the Home screen."""

    indication: str
    label: str
    description: str
    total: int
    alert_count: int
    items: list[FeedNewsItem]


class FeedHome(BaseModel):
    """The Home screen — one card per indication feed."""

    feeds: list[FeedSummary]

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
    # the content-type chip, source-trust tier, materiality score, the "so-what",
    # and whether the topic is the article's subject.
    event_date: datetime | None = None
    content_type: str | None = None
    source_tier: int | None = None
    materiality: int | None = None
    so_what: str | None = None
    subject_match: bool | None = None
    is_alert: bool = False
    # Semantic-dedup cluster — the same story reported by other outlets.
    duplicates: list[RelatedArticle] = []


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

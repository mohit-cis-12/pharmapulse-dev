"""Schemas for the Search Archive API."""
from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel

from app.models.enrichment import Priority


class SearchResultItem(BaseModel):
    """One article in a search result list."""

    article_id: uuid.UUID
    title: str
    headline: str | None = None
    summary: str | None = None
    url: str
    feed_key: str | None = None
    event_type: str | None = None
    priority: Priority | None = None
    published_at: datetime | None = None
    scraped_at: datetime | None = None
    # Cosine similarity 0–1 — only populated for semantic-mode results.
    similarity: float | None = None


class SearchResults(BaseModel):
    """Search response — the query echoed back plus ranked results."""

    query: str
    mode: str
    total: int
    items: list[SearchResultItem]

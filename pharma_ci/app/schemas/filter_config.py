"""Schemas for the per-feed news Filter API."""
from __future__ import annotations

from pydantic import BaseModel, Field


class FilterConfigRead(BaseModel):
    """A feed's filter configuration as returned to the UI."""

    feed_key: str
    include_keywords: list[str]
    exclude_keywords: list[str]
    blocked_publishers: list[str]
    recency_hours: int
    ai_relevance_enabled: bool


class FilterConfigUpdate(BaseModel):
    """Payload to update a feed's filter configuration."""

    include_keywords: list[str] = Field(default_factory=list)
    exclude_keywords: list[str] = Field(default_factory=list)
    blocked_publishers: list[str] = Field(default_factory=list)
    recency_hours: int = Field(default=24, ge=1, le=8760)
    ai_relevance_enabled: bool = True

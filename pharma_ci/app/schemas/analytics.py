"""Schemas for the Analytics dashboard."""
from __future__ import annotations

from pydantic import BaseModel


class TrendPoint(BaseModel):
    """One day on the ingest trend line."""

    date: str  # YYYY-MM-DD
    count: int


class EntityCount(BaseModel):
    """A normalized entity and how many articles mention it."""

    name: str
    count: int


class AnalyticsOverview(BaseModel):
    """The full analytics payload — trends, distributions and top entities."""

    range_days: int
    total_articles: int
    enriched_articles: int
    duplicate_articles: int
    # processed / (processed + filtered_out) — share of fetched news that passed
    # the ingest relevance gate (NOT a content-on-topic judgement).
    relevance_rate: float
    # enriched with subject_match != False / enriched — share of enriched articles
    # that are actually on-topic for their feed (the real signal a CI lead wants).
    on_topic_rate: float
    daily_ingest: list[TrendPoint]
    by_feed: dict[str, int]
    by_priority: dict[str, int]
    by_event_type: dict[str, int]
    top_companies: list[EntityCount]
    top_molecules: list[EntityCount]

"""Per-feed news filter configuration.

One row per feed (MASH / AUD / ALD). Holds the user-tunable filter knobs that
decide what news is kept vs. dropped — edited from the in-app Filter page:

* ``include_keywords``    — keep an article if its text contains any of these
  (an additive OR layer on top of the KeywordRule matrix).
* ``exclude_keywords``    — drop an article if its text contains any of these.
* ``blocked_publishers``  — drop an article whose URL host matches any of these.
* ``recency_hours``       — drop articles older than this window.
* ``ai_relevance_enabled``— whether the LLM relevance gate may filter articles.
* ``last_fetch_at``       — wall-clock time of the most recent fetch attempt
  for this feed (set by the workers, used by the UI's "Last fetch" stat).
"""
from __future__ import annotations

from sqlalchemy import Boolean, Column, DateTime, Integer, String
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.sql import func

from app.database import Base


class FeedFilterConfig(Base):
    """The filter configuration for one feed."""

    __tablename__ = "feed_filter_configs"

    feed_key = Column(String(32), primary_key=True)  # MASH / AUD / ALD
    include_keywords = Column(JSONB, nullable=False, default=list)
    exclude_keywords = Column(JSONB, nullable=False, default=list)
    blocked_publishers = Column(JSONB, nullable=False, default=list)
    recency_hours = Column(Integer, nullable=False, default=24)
    ai_relevance_enabled = Column(Boolean, nullable=False, default=True)
    # Wall-clock timestamp of the most recent fetch attempt — written by
    # fetch_feed / fetch_publisher_feed at task completion, regardless of
    # whether any articles were ingested. Powers the UI "Last fetch" stat
    # so it reflects worker activity, not last successful ingestion.
    last_fetch_at = Column(DateTime(timezone=True), nullable=True)
    updated_at = Column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=True,
    )

    def __repr__(self) -> str:
        return f"<FeedFilterConfig feed_key={self.feed_key!r}>"

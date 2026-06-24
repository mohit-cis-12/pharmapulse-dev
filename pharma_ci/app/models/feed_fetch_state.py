"""Per-feed per-channel fetch state (scaling Phase 0).

One row per ``(feed_key, channel)``. Holds the per-channel last-fetch timestamp
the tier-aware dispatcher uses to decide when a channel is next DUE, plus an
opaque resume cursor.

This is deliberately SEPARATE from ``feed_filter_configs.last_fetch_at`` (a
single shared per-feed stamp). Because the publisher channel fetches far more
often than google (hot tier: 20 min vs 120 min), a single shared stamp meant
the frequent publisher fetch kept resetting it below the google cadence, so the
google channel was permanently "not due" and never ran. The per-channel stamp
here fixes that — see :func:`app.scheduling.select_due_indications`.
"""
from __future__ import annotations

from sqlalchemy import Column, DateTime, ForeignKey, String
from sqlalchemy.dialects.postgresql import JSONB

from app.database import Base


class FeedFetchState(Base):
    """Per-``(feed, channel)`` fetch cursor + last-fetch timestamp."""

    __tablename__ = "feed_fetch_state"

    # FK mirrors the DDL (REFERENCES therapy_areas(key) ON DELETE CASCADE) so the
    # ORM knows feed_fetch_state depends on therapy_areas — without it, mixed
    # inserts (seed a feed + its fetch-state in one flush) can emit in the wrong
    # order and FK-violate.
    feed_key = Column(
        String(32),
        ForeignKey("therapy_areas.key", ondelete="CASCADE"),
        primary_key=True,
    )
    channel = Column(String(16), primary_key=True)  # "google" | "publisher"
    cursor = Column(JSONB, nullable=True)
    fetched_at = Column(DateTime(timezone=True), nullable=True)

    def __repr__(self) -> str:
        return f"<FeedFetchState feed_key={self.feed_key!r} channel={self.channel!r}>"

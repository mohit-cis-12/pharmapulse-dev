"""Source→feed membership (P2-A1/A6) — the N:M source↔feed CONFIG plane.

One row per ``(source_id, feed_key)`` declaring that a source supplies an indication feed.
Replaces the implicit 1:1 ``Source.scrapegraph_config['feed_key']`` / ``therapy_areas[0]``
binding (P2-A4): a source can supply MASH, ALD and 2,998 others as rows, not as a single
config value. ``enabled`` lets an analyst pause a source for ONE feed without removing it from
others; ``priority_override`` / ``keyword_group_override`` move per-feed link metadata off the
article onto the relationship (P2-B6).

This is SOURCE CONFIG, NOT an article/trial membership FLEET plane — it is not in the
coordinator's ``PLANE_LOCK``, so its writes (the backfill, analyst CRUD) take no plane lock.
The table + columns are owned by Phase 0 (``scripts/create_source_feeds_table.py`` +
``scripts/add_source_feeds_link_columns.py``); this ORM model is the P2 read-path over it
(build-order item 2.1). Plain columns (no ORM ``ForeignKey``) — the DB owns the constraints
(``feed_key`` FKs ``therapy_areas.key``; ``source_id`` FKs ``sources.id``), consistent with the
Phase-0 substrate convention.
"""
from __future__ import annotations

import uuid

from sqlalchemy import Boolean, Column, DateTime, Integer, String
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.sql import func

from app.database import Base


class SourceFeed(Base):
    """One source's assignment to one indication feed (the N:M source↔feed config plane)."""

    __tablename__ = "source_feeds"

    id = Column(PGUUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    # The source supplying the feed, and the indication feed key it is assigned to.
    source_id = Column(PGUUID(as_uuid=True), nullable=False, index=True)
    feed_key = Column(String(32), nullable=False, index=True)
    # Per-link config: pause this source for ONE feed; override its routing metadata per feed.
    enabled = Column(Boolean, nullable=False, server_default="true")
    priority_override = Column(String(16), nullable=True)
    keyword_group_override = Column(Integer, nullable=True)
    # Provenance (P2-A6): the analyst (UUID) who added the link; NULL for a backfilled link.
    assigned_by = Column(PGUUID(as_uuid=True), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    def __repr__(self) -> str:
        return f"<SourceFeed source={self.source_id} feed={self.feed_key!r} enabled={self.enabled}>"

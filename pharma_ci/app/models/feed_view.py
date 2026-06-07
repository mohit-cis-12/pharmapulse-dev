"""Feed redesign — saved views (lenses) and the auditable muted shelf.

A **FeedView** is a saved lens over one feed (MASH / AUD / ALD): a named set of
tick-criteria that decide what the feed shows. v1 is a single SHARED config per
feed (no per-user overlays yet — see Feed-Redesign-Plan.md §7), so there is no
``owner_user_id``.

A **FeedMute** is one entry on the "muted shelf": a non-destructive, reversible,
audited suppression of an article / source / event-type / entity. Un-muting is
just deleting the row. Nothing is ever hard-deleted from the feed.
"""
from __future__ import annotations

import uuid

from sqlalchemy import Boolean, Column, DateTime, Integer, String, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.sql import func

from app.database import Base


class FeedView(Base):
    """A saved coverage/materiality lens for one feed (shared, v1)."""

    __tablename__ = "feed_views"

    id = Column(PGUUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    feed_key = Column(String(32), nullable=False, index=True)  # MASH / AUD / ALD
    name = Column(String(128), nullable=False)
    # The default lens shown when no view is selected (one per feed).
    is_default = Column(Boolean, nullable=False, default=False)
    # Seeded presets ("Leadership brief" / "Deep monitoring") can't be deleted
    # from the UI; user-made views can.
    is_system = Column(Boolean, nullable=False, default=False)
    position = Column(Integer, nullable=False, default=0)
    # The tick-criteria doc — schemaless so adding a new toggle never needs a
    # migration. See Feed-Redesign-Plan.md §2.1 for the shape.
    criteria = Column(JSONB, nullable=False, default=dict)
    created_at = Column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at = Column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=True,
    )

    def __repr__(self) -> str:  # pragma: no cover
        return f"<FeedView {self.feed_key} {self.name!r} default={self.is_default}>"


class FeedMute(Base):
    """One non-destructive, audited suppression on a feed's muted shelf."""

    __tablename__ = "feed_mutes"

    id = Column(PGUUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    feed_key = Column(String(32), nullable=False, index=True)
    # article | source | event_type | entity
    target_kind = Column(String(32), nullable=False)
    # article_id (uuid str) / publisher-domain / event_type / company name
    target_value = Column(String(1024), nullable=False)
    reason = Column(Text, nullable=True)
    created_by = Column(String(320), nullable=True)  # user email, for the audit
    created_at = Column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    def __repr__(self) -> str:  # pragma: no cover
        return f"<FeedMute {self.feed_key} {self.target_kind}={self.target_value!r}>"

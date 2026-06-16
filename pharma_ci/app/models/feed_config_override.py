"""Per-feed config override STORE (P3-B1) — the ``overrides`` half of ``effective = template ⊕ overrides``.

ONE row per feed (``feed_key`` = ``therapy_areas.key``). ``payload`` is a sparse JSONB doc shaped
exactly like :class:`~app.models.config_template.ConfigTemplate.payload` — ``{kind: delta}`` over the
templatable kinds — holding ONLY where this feed deviates from its inherited class template. A feed
that uses its class defaults verbatim has no row here.

``app.config_resolver.resolve`` loads this (``_overrides_for``) and folds it on top of the merged
class payload via the same A4 merge primitives used for inheritance, so an override delta combines
with the class default identically to a child-class delta combining with its parent.

SCHEMA OWNED BY ``scripts/create_feed_config_overrides_table.py``; per the r9 §3 D6 convention this is
the ORM MODEL ONLY (no ``create_all`` of a divergent column set). ``feed_key`` is a plain column (the
DB owns the self/registry FK), matching ``therapy_area.py`` — keeps a stray ``create_all`` from
resolving constraints against unmapped tables.
"""
from __future__ import annotations

from sqlalchemy import Column, DateTime, Integer, String
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.sql import func

from app.database import Base


class FeedConfigOverride(Base):
    """One feed's sparse config deltas over its inherited class template."""

    __tablename__ = "feed_config_overrides"

    # = therapy_areas.key (DB-enforced FK ON DELETE CASCADE). The feed this override doc belongs to.
    feed_key = Column(String(32), primary_key=True)
    # {kind: delta} over the templatable kinds (same shape as ConfigTemplate.payload); JSONB so a new
    # templatable kind never needs a migration.
    payload = Column(JSONB, nullable=False, server_default="{}")
    # Bumped on every override write (P3-A5 cache invalidation pairs with ConfigTemplate.version).
    version = Column(Integer, nullable=False, server_default="1")
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(DateTime(timezone=True), nullable=True)

    def __repr__(self) -> str:  # pragma: no cover
        return f"<FeedConfigOverride {self.feed_key!r} v{self.version}>"

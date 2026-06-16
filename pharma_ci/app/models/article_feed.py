"""Article→feed membership (P2-A1) — the AUTHORITATIVE indication-membership plane.

One row per ``(article, feed_key)`` the routing pipeline matched. In P2 this becomes the
sole membership authority (mechanism #2 / N1.05 plane authority, r4-fleet-coordinator.md
§2c): ``ArticleAIAnalysis.content_indications[]`` becomes a DERIVED cache written only by
the N1.05 DERIVE step, and the rule-matcher PROMOTES matches into this table.

The table + routing columns are owned by Phase 0 (``scripts/create_article_feeds_table.py``
+ ``scripts/add_article_feeds_routing_columns.py``); this ORM model + the read accessor
(``app/membership.py``) are the P2 read-path over it (build-order item 2.1). Plain columns
(no ORM ``ForeignKey``) — the DB owns the constraints; the model is read-only over the
existing table, consistent with the Phase-0 substrate convention.
"""
from __future__ import annotations

import uuid

from sqlalchemy import Boolean, Column, DateTime, Integer, String
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.sql import func

from app.database import Base


class ArticleFeed(Base):
    """One article's membership in one indication feed (the authoritative plane)."""

    __tablename__ = "article_feeds"

    id = Column(PGUUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    # The article this membership is for, and the indication feed key it belongs to.
    article_id = Column(PGUUID(as_uuid=True), nullable=False, index=True)
    feed_key = Column(String(32), nullable=False, index=True)
    # Provenance of the match (P2-A4/A6): how + which rule put the article in this feed.
    matched_by = Column(String(64), nullable=True)
    routing_basis = Column(String(32), nullable=True)   # keyword_rule | class_rollup | manual | ...
    keyword_priority = Column(String(16), nullable=True)
    keyword_group = Column(Integer, nullable=True)
    matched_rule_id = Column(PGUUID(as_uuid=True), nullable=True)
    # B4-pre2: the content-vs-surfacing discriminator. true = the content scan classified this feed
    # as ABOUT-NESS; false = a surfacing-only membership (the article matched the feed's keyword rule
    # / source crawl but is not about it). feed_keys_for is the FULL union; the about-ness readers
    # (S012 buzz, by-indication tallies) read WHERE is_content. Maintained by membership.promote_*.
    is_content = Column(Boolean, nullable=False, server_default="false")
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    def __repr__(self) -> str:
        return f"<ArticleFeed article={self.article_id} feed={self.feed_key!r}>"

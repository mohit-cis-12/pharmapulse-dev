"""Collaboration models (Plan.txt D58) — comments / notes on articles.

Lets analysts annotate an article ("watch this", "brief leadership", "@sarah
take a look"). ``article_id`` is a logical reference to ``articles.id`` with no
enforced FK, because ``articles`` is a TimescaleDB hypertable and can't be an FK
target (same pattern as the Tier-2 intelligence tables).
"""
from __future__ import annotations

import uuid

from sqlalchemy import Column, DateTime, ForeignKey, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.sql import func

from app.database import Base


class ArticleComment(Base):
    """A user comment / note attached to an article."""

    __tablename__ = "article_comments"

    id = Column(PGUUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    article_id = Column(PGUUID(as_uuid=True), nullable=False, index=True)
    user_id = Column(PGUUID(as_uuid=True), nullable=True, index=True)
    author_name = Column(Text, nullable=True)
    body = Column(Text, nullable=False)
    # @mention / assignment target (an email), parsed from the body or set explicitly.
    assignee = Column(String(512), nullable=True, index=True)
    created_at = Column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    def __repr__(self) -> str:  # pragma: no cover
        return f"<ArticleComment article={self.article_id} by={self.author_name!r}>"


class Collection(Base):
    """A saved 'deck' of articles (Plan.txt D59), shareable via a read-only token."""

    __tablename__ = "collections"

    id = Column(PGUUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id = Column(PGUUID(as_uuid=True), nullable=True, index=True)
    name = Column(String(255), nullable=False)
    # Opaque token for a public, read-only share link.
    share_token = Column(String(64), nullable=False, unique=True, index=True, default=lambda: uuid.uuid4().hex)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    def __repr__(self) -> str:  # pragma: no cover
        return f"<Collection {self.name!r} user={self.user_id}>"


class CollectionItem(Base):
    """An article in a collection."""

    __tablename__ = "collection_items"
    __table_args__ = (
        UniqueConstraint("collection_id", "article_id", name="uq_collection_item"),
    )

    id = Column(PGUUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    collection_id = Column(
        PGUUID(as_uuid=True), ForeignKey("collections.id", ondelete="CASCADE"),
        nullable=False, index=True,
    )
    article_id = Column(PGUUID(as_uuid=True), nullable=False)  # logical ref (hypertable)
    title = Column(Text, nullable=True)
    url = Column(Text, nullable=True)
    added_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

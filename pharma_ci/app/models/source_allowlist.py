"""Global trusted-source allowlist.

A single-row table holding the platform-wide allowlist of trusted publishers.
When enabled, ingestion keeps only articles whose URL host or publisher name
matches one of the patterns — syndicated / reiterated copies from untrusted
aggregator sites are dropped *before* AI enrichment, which cuts API cost.

This is the inverse of ``FeedFilterConfig.blocked_publishers`` (a denylist):
the allowlist is restrictive (keep only these) rather than permissive.
"""
from __future__ import annotations

from sqlalchemy import Boolean, Column, DateTime, Integer
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.sql import func

from app.database import Base


class SourceAllowlist(Base):
    """The single global trusted-source allowlist row (id is always 1)."""

    __tablename__ = "source_allowlist"

    id = Column(Integer, primary_key=True, default=1)
    enabled = Column(Boolean, nullable=False, default=True)
    # Domain / publisher-name substrings — matched against the article URL
    # host and the publisher display name.
    patterns = Column(JSONB, nullable=False, default=list)
    updated_at = Column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=True,
    )

    def __repr__(self) -> str:
        return f"<SourceAllowlist enabled={self.enabled} patterns={len(self.patterns or [])}>"

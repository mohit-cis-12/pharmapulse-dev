"""Therapy-area registry (Plan.txt B14) — de-hardcode MASH/AUD/ALD.

A configurable list of tracked therapeutic areas. v1 owns the two pieces the
intelligence layer needs to be TA-agnostic: the indication **key** used across
filters/feeds, and the **CT.gov condition query** the landscape sync runs. (Feed
keywords, enrichment criteria and the MoA map are seeded for the defaults and
remain future de-hardcoding work.)
"""
from __future__ import annotations

import uuid

from sqlalchemy import Boolean, Column, DateTime, Integer, String, Text
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.sql import func

from app.database import Base


class TherapyArea(Base):
    """One tracked therapeutic area (e.g. MASH)."""

    __tablename__ = "therapy_areas"

    id = Column(PGUUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    # Short uppercase key used as the indication tag everywhere (MASH/AUD/ALD/…).
    key = Column(String(32), nullable=False, unique=True, index=True)
    label = Column(String(255), nullable=False)
    # CT.gov v2 condition query (boolean OR over synonyms) for the landscape sync.
    ct_gov_query = Column(Text, nullable=True)
    enabled = Column(Boolean, nullable=False, default=True)
    is_default = Column(Boolean, nullable=False, default=False)  # the 3 seeded TAs
    position = Column(Integer, nullable=False, default=0)
    created_at = Column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    def __repr__(self) -> str:  # pragma: no cover
        return f"<TherapyArea {self.key} enabled={self.enabled}>"

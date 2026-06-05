"""Accumulated background intelligence per canonical entity.

Populated by the Final-Alert Debrief: each fact extracted from a shipped alert
is stored under its company/asset (entity_value matches
``ArticleEntity.normalized_value``), with provenance + timestamp. Shown on the
entity pages and fed back into future alert/battlecard/summary generation so the
knowledge base learns from every alert.
"""
from __future__ import annotations

import uuid

from sqlalchemy import Column, DateTime, ForeignKey, String, Text
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.sql import func

from app.database import Base


class EntityIntel(Base):
    __tablename__ = "entity_intel"

    id = Column(PGUUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    entity_type = Column(String(32), nullable=False, index=True)  # company|product|molecule
    entity_value = Column(String(512), nullable=False, index=True)  # canonical name
    fact = Column(Text, nullable=False)
    category = Column(String(64), nullable=True)  # pipeline|clinical|regulatory|deal|commercial|other
    source_label = Column(String(512), nullable=True)  # e.g. "Final alert: <title>"
    created_by = Column(
        PGUUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    created_at = Column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    def __repr__(self) -> str:
        return f"<EntityIntel {self.entity_type}:{self.entity_value!r}>"

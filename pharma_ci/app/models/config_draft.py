"""Onboarding draft (P5-B) — a generated, not-yet-published config item.

One row per (indication, kind, generated item) produced by the onboarding generators (B1 sponsor-data
competition groups, B2 LLM synonyms/keywords/competitors, B4 CT.gov query). ``status`` is
``draft`` until an analyst approves it (→ promoted to its live table) or rejects it. Carries
``confidence`` + ``provenance`` so the Wizard review can show how each item was produced.

SCHEMA OWNED BY ``scripts/create_config_drafts_table.py``; ORM model only.
"""
from __future__ import annotations

import uuid

from sqlalchemy import Column, DateTime, Float, String
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.sql import func

from app.database import Base


class ConfigDraft(Base):
    """A generated config item awaiting review (never auto-published)."""

    __tablename__ = "config_drafts"

    id = Column(PGUUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    indication_key = Column(String(32), nullable=False, index=True)  # FK -> therapy_areas.key (DB-enforced)
    kind = Column(String(32), nullable=False)        # competition_groups | keyword_rules | synonyms | ct_gov_query | …
    payload = Column(JSONB, nullable=False, server_default="{}")
    status = Column(String(16), nullable=False, server_default="draft")  # draft | approved | rejected
    confidence = Column(Float, nullable=True)
    provenance = Column(String(64), nullable=True)   # sponsor_data | llm | mondo | …
    created_by = Column(String(320), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    def __repr__(self) -> str:  # pragma: no cover
        return f"<ConfigDraft {self.indication_key} {self.kind} {self.status}>"

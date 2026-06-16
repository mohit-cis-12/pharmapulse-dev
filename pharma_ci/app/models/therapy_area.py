"""Therapy-area registry (Plan.txt B14) — de-hardcode MASH/AUD/ALD.

A configurable list of tracked therapeutic areas. v1 owns the two pieces the
intelligence layer needs to be TA-agnostic: the indication **key** used across
filters/feeds, and the **CT.gov condition query** the landscape sync runs. (Feed
keywords, enrichment criteria and the MoA map are seeded for the defaults and
remain future de-hardcoding work.)
"""
from __future__ import annotations

import uuid

from sqlalchemy import ARRAY, Boolean, Column, DateTime, Float, Integer, String, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.sql import func

from app.database import Base


class TherapyArea(Base):
    """One tracked therapeutic area (e.g. MASH).

    The scaling-plan columns below are materialized by Phase-0 migrations
    (``add_therapy_area_{scaling,lifecycle,routing}_columns.py``); the DB enforces
    their FKs/defaults. They are declared here as plain columns (no ORM
    ``ForeignKey`` to keep ``create_all`` from resolving unmapped tables like
    ``config_templates``) so the registry accessor / API can read+write them.
    """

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

    # ── Scaling columns (P0-A2 / add_therapy_area_scaling_columns.py) ──
    activity_tier = Column(String(16), nullable=False, server_default="standard")  # hot|standard|longtail|paused
    # P5 onboarding lifecycle machine (app/onboarding.py) — draft|activating|backfilling|live|failed|
    # paused|archived. The legacy 'active'/'error' server_default predates it; the sync path no longer
    # writes here (sync health = last_synced_at, decoupled). New rows land 'draft' via the API.
    onboarding_status = Column(String(16), nullable=False, server_default="active")
    last_synced_at = Column(DateTime(timezone=True), nullable=True)  # sync freshness/health (F8 SLA reads this)
    ontology_term_id = Column(PGUUID(as_uuid=True), nullable=True, index=True)  # FK -> ontology_terms.id (DB-enforced)
    keyword_terms = Column(ARRAY(String), nullable=True)  # the topical vocab (was materiality.INDICATION_TERMS)
    config_template_key = Column(String(64), nullable=True)  # FK -> config_templates.class_key (DB-enforced)

    # ── Lifecycle axis (D2 / add_therapy_area_lifecycle_columns.py) — orthogonal to onboarding_status ──
    status = Column(String(16), nullable=False, server_default="active")  # active|deprecated
    deprecated_at = Column(DateTime(timezone=True), nullable=True)

    # ── Routing / discriminator (add_therapy_area_routing_columns.py) ──
    parent_key = Column(String(32), nullable=True)  # self-FK -> therapy_areas.key (the class rollup, DB-enforced)
    discriminator_terms = Column(JSONB, nullable=True)
    locales = Column(JSONB, nullable=True)
    discriminator_status = Column(String(24), nullable=True)
    discriminator_separability = Column(Float, nullable=True)

    def __repr__(self) -> str:  # pragma: no cover
        return f"<TherapyArea {self.key} enabled={self.enabled} tier={self.activity_tier}>"

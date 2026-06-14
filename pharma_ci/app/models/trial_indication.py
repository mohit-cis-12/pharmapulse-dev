"""Trial→indication membership (P2-A7) — multi-indication membership for landscape trials.

The trial-side analogue of ``article_feeds``: one row per ``(nct_id, indication)`` a trial
covers, with provenance (``source``). This lets a trial belong to MULTIPLE indications,
superseding the single ``LandscapeTrial.indication`` scalar as the membership authority
for trials. Table created in Phase 0 (P0-E1); the DB owns PK(id) + UNIQUE(nct_id,
indication); no hard FKs (logical refs per G3/G4). This ORM model + the read accessors
(``app/membership.py``) are the P2 read-path over it (build-order item 2.2).
"""
from __future__ import annotations

import uuid

from sqlalchemy import Column, DateTime, String
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.sql import func

from app.database import Base


class TrialIndication(Base):
    """One trial's membership in one indication (the trial membership plane)."""

    __tablename__ = "trial_indications"

    id = Column(PGUUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    nct_id = Column(String, nullable=False, index=True)
    indication = Column(String(32), nullable=False, index=True)
    source = Column(String(32), nullable=False)   # ctgov | manual | ontology | alias | ...
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    def __repr__(self) -> str:
        return f"<TrialIndication nct={self.nct_id!r} indication={self.indication!r}>"

"""Curated event-history (T4) — the proprietary, compounding moat.

``CuratedEvent`` is one canonical, deduped competitive event (a readout, approval,
trial change, deal, safety signal …) on a per-indication timeline, aggregated from
the structured streams the platform already produces (signals, catalysts, trial
changes, deals). What makes it a *moat* is the **analyst-in-the-loop validation**:
each event carries a ``validation_status`` an analyst can confirm / correct / flag,
turning the accumulating record into proprietary, human-validated gold that's hard
to copy. Re-builds upsert by ``dedup_key`` and never clobber a human validation.
"""
from __future__ import annotations

import uuid

from sqlalchemy import Column, Date, DateTime, Float, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.sql import func

from app.database import Base


class CuratedEvent(Base):
    __tablename__ = "curated_events"
    __table_args__ = (UniqueConstraint("dedup_key", name="uq_curated_events_dedup_key"),)

    id = Column(PGUUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    event_date = Column(Date, nullable=True, index=True)
    # readout | approval | crl | trial_change | deal | safety | signal | other
    event_type = Column(String(32), nullable=False, index=True)
    company = Column(String(512), nullable=True)
    asset = Column(String(512), nullable=True, index=True)
    indication = Column(String(64), nullable=True, index=True)
    title = Column(Text, nullable=False)
    magnitude = Column(String(128), nullable=True)
    so_what = Column(Text, nullable=True)
    source_kind = Column(String(24), nullable=True)   # signal | catalyst | trial_change | article
    source_ref = Column(String(64), nullable=True)
    url = Column(String(1024), nullable=True)
    confidence = Column(Float, nullable=True)
    # analyst-in-the-loop
    validation_status = Column(String(16), nullable=False, default="unvalidated", index=True)
    validated_by = Column(PGUUID(as_uuid=True), nullable=True)
    validated_at = Column(DateTime(timezone=True), nullable=True)
    validation_note = Column(Text, nullable=True)

    dedup_key = Column(String(256), nullable=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=True)

    def __repr__(self) -> str:  # pragma: no cover
        return f"<CuratedEvent {self.event_date} {self.event_type} {self.asset!r} {self.validation_status}>"

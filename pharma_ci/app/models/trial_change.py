"""Trial Change Intelligence (Phase 3) — versioned trial snapshots + graded,
interpreted field-level changes.

``TrialVersion`` stores the normalized snapshot of a trial at a CT.gov record
version. ``TrialChange`` is one detected change between two versions, already
graded for materiality and annotated with a competitive "so-what" — the unit the
feed and the per-trial timeline render.
"""
from __future__ import annotations

import uuid

from sqlalchemy import (
    Column,
    Date,
    DateTime,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.sql import func

from app.database import Base


class TrialVersion(Base):
    """A normalized snapshot of a trial at one CT.gov record version."""

    __tablename__ = "trial_versions"
    __table_args__ = (
        UniqueConstraint("nct_id", "version_no", name="uq_trial_version"),
    )

    id = Column(PGUUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    nct_id = Column(String(32), nullable=False, index=True)
    version_no = Column(Integer, nullable=False)
    version_date = Column(Date, nullable=True, index=True)
    # Normalized, JSON-serializable fields we diff (status, enrollment, dates,
    # sites, sponsor, phase, primary_outcomes, …) — see app/trial_diff.py.
    snapshot = Column(JSONB, nullable=False, default=dict)
    content_hash = Column(String(64), nullable=True)
    fetched_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class TrialChange(Base):
    """One graded, interpreted change between two trial versions."""

    __tablename__ = "trial_changes"
    __table_args__ = (
        UniqueConstraint(
            "nct_id", "field", "version_to", name="uq_trial_change"
        ),
    )

    id = Column(PGUUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    nct_id = Column(String(32), nullable=False, index=True)
    indication = Column(String(32), nullable=True, index=True)
    asset = Column(String(512), nullable=True, index=True)
    sponsor = Column(String(512), nullable=True)
    title = Column(Text, nullable=True)
    # status | enrollment | primary_completion | completion | start | phase |
    # sites | sponsor | primary_outcomes | eligibility
    field = Column(String(48), nullable=False, index=True)
    old_value = Column(Text, nullable=True)
    new_value = Column(Text, nullable=True)
    magnitude = Column(String(128), nullable=True)
    # up | down | slip | accel | add | remove | flip | none
    direction = Column(String(16), nullable=True)
    materiality = Column(Integer, nullable=False, default=0, index=True)
    so_what = Column(Text, nullable=True)
    version_from = Column(Integer, nullable=True)
    version_to = Column(Integer, nullable=True)
    version_from_date = Column(Date, nullable=True)
    version_to_date = Column(Date, nullable=True, index=True)
    # Logical link to the feed article rendered from this change (no FK —
    # articles is a TimescaleDB hypertable and can't be an FK target).
    article_id = Column(PGUUID(as_uuid=True), nullable=True, index=True)
    signal_id = Column(PGUUID(as_uuid=True), nullable=True)
    detected_at = Column(
        DateTime(timezone=True), server_default=func.now(), nullable=False, index=True
    )

    def __repr__(self) -> str:  # pragma: no cover
        return f"<TrialChange {self.nct_id} {self.field} {self.old_value}->{self.new_value}>"

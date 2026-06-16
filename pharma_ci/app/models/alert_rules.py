"""Unified alert rules + digest accumulator (slice 3.2 — P039-S001/S012 + P043).

Two tables that turn today's scattered hardcoded alert thresholds into one
tunable, auditable layer:

* ``alert_rules``       — a rule = source + conditions + urgency. A NULL
  ``owner_user_id`` marks a SYSTEM rule (the platform's default posture,
  visible to everyone, managed by admins, disable-able but never deletable).
  ``urgency`` decides the fatigue posture: ``immediate`` fires a real-time
  Alert into the review queue; ``digest`` accumulates into one daily roll-up.
* ``alert_digest_items`` — the digest accumulator: one row per matched
  candidate awaiting the daily flush. ``candidate_key`` dedups re-detections
  of the same underlying event within a flush window; ``flushed_at`` is
  stamped when the item is rolled into a digest Alert.

``source`` / ``urgency`` are strings, not DB enums, so new sources can be
added without a migration (repo convention). Ownership follows the repo's
user-reference convention: a UUID FK to ``users.id`` (see Monitor et al.) —
nullable here because system rules have no owner. ``rule_id`` on digest items
is a logical, FK-less reference (the monitors pattern); the delete endpoint
cleans items up, and the flusher tolerates orphans.
"""
from __future__ import annotations

import uuid

from sqlalchemy import Boolean, Column, DateTime, ForeignKey, String, Text, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.sql import func

from app.database import Base


class AlertRule(Base):
    """One alert rule: a candidate source + conditions + an urgency posture."""

    __tablename__ = "alert_rules"

    id = Column(PGUUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    # NULL = system rule (default posture, admin-managed, visible to all).
    owner_user_id = Column(
        PGUUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    name = Column(String(255), nullable=False)
    # trial_change | monitor_hit | catalyst_slip
    source = Column(String(32), nullable=False, index=True)
    # {"min_materiality": 50, "terminal_only": false, "indications": [],
    #  "fields": []} — empty list / missing key = any. min_materiality
    # defaults to 50 (the platform posture) when not set; terminal_only
    # rules bypass it (a halt is definitionally material).
    conditions = Column(JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb"))
    # immediate (real-time Alert per match) | digest (daily roll-up)
    urgency = Column(String(16), nullable=False, default="digest")
    channels = Column(JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb"))
    enabled = Column(Boolean, nullable=False, default=True, index=True)
    last_swept_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    @property
    def is_system(self) -> bool:
        return self.owner_user_id is None

    def __repr__(self) -> str:  # pragma: no cover
        who = "system" if self.is_system else f"user={self.owner_user_id}"
        return f"<AlertRule {self.name!r} {self.source} {self.urgency} {who}>"


class AlertDigestItem(Base):
    """One matched candidate queued for a rule's daily digest roll-up."""

    __tablename__ = "alert_digest_items"

    id = Column(PGUUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    # Logical reference to alert_rules.id (no FK — monitors pattern).
    rule_id = Column(PGUUID(as_uuid=True), nullable=False, index=True)
    # Stable identity of the underlying event — dedups re-detections while
    # the item is still unflushed.
    candidate_key = Column(String(128), nullable=False)
    summary = Column(Text, nullable=False)
    # The full normalized candidate (entity_refs, change, materiality, …).
    detail = Column(JSONB, nullable=True)
    occurred_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    # Set when the item is rolled into a digest Alert; NULL = pending.
    flushed_at = Column(DateTime(timezone=True), nullable=True, index=True)

    def __repr__(self) -> str:  # pragma: no cover
        state = "flushed" if self.flushed_at else "pending"
        return f"<AlertDigestItem {self.candidate_key} rule={self.rule_id} {state}>"

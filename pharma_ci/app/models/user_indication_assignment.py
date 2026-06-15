"""Per-indication RBAC + recipient assignment (P0-C1) — the scale-out replacement for the
email-keyed ``feed_recipients`` table.

ONE table, two roles of consumer (see scripts/create_user_indication_assignment_table.py):
  * **recipient delivery** — ``role='recipient'``, ``channel='to'|'bcc'`` (preserves the legacy
    ``feed_recipients.hidden`` → BCC semantics). Read by ``review._assignment_recipients``.
  * **access entitlement** — ``role='owner'|'analyst'|'viewer'``, ``channel`` NULL (access-only),
    read by the scope helpers.

A recipient here is a registered ``users`` row (``user_id`` FK), unlike the email-keyed legacy table
— so the P3-C1 recipient read is ADDITIVE (assignment-derived recipients are UNIONed with the legacy
FeedRecipient rows; external non-user emails are never dropped) and gated by RECIPIENTS_FROM_ASSIGNMENTS.

SCHEMA OWNED BY ``scripts/create_user_indication_assignment_table.py``; ORM MODEL ONLY (no create_all
of a divergent column set). FKs (``user_id`` → users.id, ``indication`` → therapy_areas.key) are plain
columns, DB-enforced — the convention used across the scaling models.
"""
from __future__ import annotations

import uuid

from sqlalchemy import Column, DateTime, String
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.sql import func

from app.database import Base


class UserIndicationAssignment(Base):
    """One (user, indication, role[, channel]) grant — recipient delivery or access entitlement."""

    __tablename__ = "user_indication_assignment"

    id = Column(PGUUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id = Column(PGUUID(as_uuid=True), nullable=False, index=True)   # FK -> users.id (DB-enforced)
    indication = Column(String(32), nullable=False, index=True)          # FK -> therapy_areas.key (DB-enforced)
    role = Column(String(32), nullable=False, server_default="recipient")  # recipient|owner|analyst|viewer
    channel = Column(String(16), nullable=True)                          # to|bcc (delivery); null = access-only
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    def __repr__(self) -> str:  # pragma: no cover
        return f"<UserIndicationAssignment {self.user_id} {self.indication} {self.role}/{self.channel}>"

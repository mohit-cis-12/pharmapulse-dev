"""Dispatch-tick history (P4-A8) — one row per ``dispatch_due_feeds`` run.

Records, per channel, how many indications were due / dispatched and a per-tier breakdown, so
scheduling throughput + a stalled tier are queryable at 3,000-indication scale. Written by the
dispatcher; read by the scheduling-health admin view.

SCHEMA OWNED BY ``scripts/create_scheduler_runs_table.py`` (ORM model only).
"""
from __future__ import annotations

import uuid

from sqlalchemy import Column, DateTime, Integer, String
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.sql import func

from app.database import Base


class SchedulerRun(Base):
    """One dispatch tick's outcome."""

    __tablename__ = "scheduler_runs"

    id = Column(PGUUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    channel = Column(String(16), nullable=False)            # publisher | google
    due = Column(Integer, nullable=False, server_default="0")
    dispatched = Column(Integer, nullable=False, server_default="0")
    tier_breakdown = Column(JSONB, nullable=False, server_default="{}")  # {tier: count}
    ran_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    def __repr__(self) -> str:  # pragma: no cover
        return f"<SchedulerRun {self.channel} due={self.due} dispatched={self.dispatched}>"

"""Automation workflows — user-configurable recurring intelligence deliverables.

A ``Workflow`` is a saved recipe: a schedule (trigger) + a scope (which articles)
+ an action (v1: build a digest) + delivery (email/Slack, review-first or
auto-send). The Celery beat ``tick_workflows`` task runs due workflows and
records a ``WorkflowRun`` for each execution.

The model intentionally leaves room for future ``trigger_type='event'`` and
``action='skill'`` (branded .docx) without a schema change — both live in the
``trigger_type`` / ``action`` string columns and the JSONB config blobs.
"""
from __future__ import annotations

import uuid

from sqlalchemy import (
    Boolean,
    Column,
    DateTime,
    ForeignKey,
    Integer,
    String,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.sql import func

from app.database import Base


class Workflow(Base):
    """A configurable automation recipe (v1: scheduled digest)."""

    __tablename__ = "workflows"

    id = Column(PGUUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    name = Column(String(255), nullable=False)
    owner_user_id = Column(
        PGUUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    enabled = Column(Boolean, nullable=False, default=True, server_default=text("true"))

    # Trigger — v1 only 'schedule'. ('event' reserved for later.)
    trigger_type = Column(String(20), nullable=False, default="schedule")
    frequency = Column(String(20), nullable=False, default="daily")  # daily | weekly
    day_of_week = Column(Integer, nullable=True)  # 0=Mon..6=Sun (weekly only)
    hour = Column(Integer, nullable=False, default=7)  # UTC
    minute = Column(Integer, nullable=False, default=0)  # UTC

    # Scope — {indications:[], min_priority:'any|low|medium|high',
    #          event_types:[], window_hours:int}
    scope = Column(JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb"))

    # Action — v1 only 'digest'. ('skill' reserved for later.)
    action = Column(String(20), nullable=False, default="digest")

    # Delivery — {email_recipients:[], slack:bool, mode:'review'|'auto_send'}
    delivery = Column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )

    last_run_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    def __repr__(self) -> str:
        return f"<Workflow id={self.id} name={self.name!r} enabled={self.enabled}>"


class WorkflowRun(Base):
    """One execution of a workflow — the in-app run history / observability."""

    __tablename__ = "workflow_runs"

    id = Column(PGUUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    workflow_id = Column(
        PGUUID(as_uuid=True),
        ForeignKey("workflows.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    run_at = Column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    status = Column(String(20), nullable=False, default="ok")  # ok | empty | error
    item_count = Column(Integer, nullable=False, default=0)
    # The review-queue digest Alert this run created (review mode), if any.
    alert_id = Column(PGUUID(as_uuid=True), nullable=True)
    detail = Column(String(512), nullable=True)

    def __repr__(self) -> str:
        return f"<WorkflowRun id={self.id} wf={self.workflow_id} status={self.status}>"

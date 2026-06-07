"""Schemas for the workflows API."""
from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel

from app.models.workflow import Workflow, WorkflowRun


class WorkflowScope(BaseModel):
    indications: list[str] = []
    min_priority: str = "any"  # any | low | medium | high
    event_types: list[str] = []
    window_hours: int = 24
    watchlist: bool = False  # restrict to the workflow owner's followed entities


class WorkflowDelivery(BaseModel):
    email_recipients: list[str] = []
    slack: bool = False
    mode: str = "review"  # review | auto_send


class WorkflowCreate(BaseModel):
    name: str
    enabled: bool = True
    trigger_type: str = "schedule"  # schedule | event
    frequency: str = "daily"  # daily | weekly
    day_of_week: int | None = None  # 0=Mon..6=Sun (weekly only)
    hour: int = 7
    minute: int = 0
    action: str = "digest"  # digest | intel_digest (what changed / what's coming)
    scope: WorkflowScope = WorkflowScope()
    delivery: WorkflowDelivery = WorkflowDelivery()


class WorkflowUpdate(BaseModel):
    name: str | None = None
    enabled: bool | None = None
    trigger_type: str | None = None
    frequency: str | None = None
    day_of_week: int | None = None
    hour: int | None = None
    minute: int | None = None
    scope: WorkflowScope | None = None
    delivery: WorkflowDelivery | None = None


class WorkflowRead(BaseModel):
    id: str
    name: str
    enabled: bool
    trigger_type: str
    frequency: str
    day_of_week: int | None
    hour: int
    minute: int
    scope: dict
    action: str
    delivery: dict
    last_run_at: datetime | None
    created_at: datetime | None

    @classmethod
    def from_model(cls, wf: Workflow) -> "WorkflowRead":
        return cls(
            id=str(wf.id),
            name=wf.name,
            enabled=wf.enabled,
            trigger_type=wf.trigger_type,
            frequency=wf.frequency,
            day_of_week=wf.day_of_week,
            hour=wf.hour,
            minute=wf.minute,
            scope=wf.scope or {},
            action=wf.action,
            delivery=wf.delivery or {},
            last_run_at=wf.last_run_at,
            created_at=wf.created_at,
        )


class WorkflowRunRead(BaseModel):
    id: str
    workflow_id: str
    run_at: datetime | None
    status: str
    item_count: int
    alert_id: str | None
    detail: str | None

    @classmethod
    def from_model(cls, run: WorkflowRun) -> "WorkflowRunRead":
        return cls(
            id=str(run.id),
            workflow_id=str(run.workflow_id),
            run_at=run.run_at,
            status=run.status,
            item_count=run.item_count,
            alert_id=str(run.alert_id) if run.alert_id else None,
            detail=run.detail,
        )

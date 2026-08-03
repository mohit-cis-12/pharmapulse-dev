"""Workflows API — configurable automation recipes (v1: scheduled digests).

Reads require any signed-in user; create/update/delete/run require the
``config.workflows`` permission (admins always pass). Running a workflow
executes it immediately via ``app.workflows_runtime.run_workflow``.
"""
from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.database import get_db
from app.dependencies import get_current_user, require_permission, require_section
from app.models.user import User
from app.models.workflow import Workflow, WorkflowRun
from app.schemas.workflow import (
    WorkflowCreate,
    WorkflowRead,
    WorkflowRunRead,
    WorkflowUpdate,
)
from app.workflows_runtime import run_workflow

router = APIRouter(
    prefix="/workflows", tags=["workflows"], dependencies=[Depends(require_section("workflow")), Depends(get_current_user)]
)

_MANAGE = require_permission("config.workflows")

_FREQUENCIES = {"daily", "weekly"}
_MODES = {"review", "auto_send"}
_PRIORITIES = {"any", "low", "medium", "high"}
_TRIGGERS = {"schedule", "event"}
_ACTIONS = {"digest", "intel_digest"}


def _validate(frequency=None, day_of_week=None, hour=None, minute=None,
              scope=None, delivery=None, trigger_type=None) -> None:
    if trigger_type is not None and trigger_type not in _TRIGGERS:
        raise HTTPException(422, "trigger_type must be 'schedule' or 'event'.")
    if frequency is not None and frequency not in _FREQUENCIES:
        raise HTTPException(422, "frequency must be 'daily' or 'weekly'.")
    if day_of_week is not None and not (0 <= int(day_of_week) <= 6):
        raise HTTPException(422, "day_of_week must be 0..6 (Mon..Sun).")
    if hour is not None and not (0 <= int(hour) <= 23):
        raise HTTPException(422, "hour must be 0..23 (UTC).")
    if minute is not None and not (0 <= int(minute) <= 59):
        raise HTTPException(422, "minute must be 0..59.")
    if scope is not None and scope.min_priority not in _PRIORITIES:
        raise HTTPException(422, f"min_priority must be one of {sorted(_PRIORITIES)}.")
    if delivery is not None and delivery.mode not in _MODES:
        raise HTTPException(422, "delivery.mode must be 'review' or 'auto_send'.")


def _get_or_404(db: Session, workflow_id: str) -> Workflow:
    try:
        wid = uuid.UUID(workflow_id)
    except ValueError:
        raise HTTPException(404, "Workflow not found.")
    wf = db.get(Workflow, wid)
    if wf is None:
        raise HTTPException(404, "Workflow not found.")
    return wf


@router.get("", response_model=list[WorkflowRead])
def list_workflows(db: Session = Depends(get_db)) -> list[WorkflowRead]:
    rows = db.query(Workflow).order_by(Workflow.created_at.asc()).all()
    return [WorkflowRead.from_model(w) for w in rows]


@router.get("/{workflow_id}", response_model=WorkflowRead)
def get_workflow(workflow_id: str, db: Session = Depends(get_db)) -> WorkflowRead:
    return WorkflowRead.from_model(_get_or_404(db, workflow_id))


@router.post("", response_model=WorkflowRead, status_code=status.HTTP_201_CREATED,
             dependencies=[Depends(_MANAGE)])
def create_workflow(
    payload: WorkflowCreate,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> WorkflowRead:
    if not payload.name.strip():
        raise HTTPException(422, "name is required.")
    _validate(payload.frequency, payload.day_of_week, payload.hour, payload.minute,
              payload.scope, payload.delivery, payload.trigger_type)
    wf = Workflow(
        name=payload.name.strip(),
        owner_user_id=user.id,
        enabled=payload.enabled,
        trigger_type=payload.trigger_type,
        frequency=payload.frequency,
        day_of_week=payload.day_of_week,
        hour=payload.hour,
        minute=payload.minute,
        scope=payload.scope.model_dump(),
        action=(payload.action if payload.action in _ACTIONS else "digest"),
        delivery=payload.delivery.model_dump(),
    )
    db.add(wf)
    db.commit()
    db.refresh(wf)
    return WorkflowRead.from_model(wf)


@router.patch("/{workflow_id}", response_model=WorkflowRead, dependencies=[Depends(_MANAGE)])
def update_workflow(
    workflow_id: str, payload: WorkflowUpdate, db: Session = Depends(get_db),
) -> WorkflowRead:
    wf = _get_or_404(db, workflow_id)
    _validate(payload.frequency, payload.day_of_week, payload.hour, payload.minute,
              payload.scope, payload.delivery, payload.trigger_type)
    if payload.name is not None:
        if not payload.name.strip():
            raise HTTPException(422, "name cannot be empty.")
        wf.name = payload.name.strip()
    if payload.enabled is not None:
        wf.enabled = payload.enabled
    if payload.trigger_type is not None:
        wf.trigger_type = payload.trigger_type
    if payload.frequency is not None:
        wf.frequency = payload.frequency
    if payload.day_of_week is not None:
        wf.day_of_week = payload.day_of_week
    if payload.hour is not None:
        wf.hour = payload.hour
    if payload.minute is not None:
        wf.minute = payload.minute
    if payload.scope is not None:
        wf.scope = payload.scope.model_dump()
    if payload.delivery is not None:
        wf.delivery = payload.delivery.model_dump()
    db.commit()
    db.refresh(wf)
    return WorkflowRead.from_model(wf)


@router.delete("/{workflow_id}", dependencies=[Depends(_MANAGE)])
def delete_workflow(workflow_id: str, db: Session = Depends(get_db)) -> dict:
    wf = _get_or_404(db, workflow_id)
    db.delete(wf)
    db.commit()
    return {"ok": True}


@router.post("/{workflow_id}/run", response_model=WorkflowRunRead,
             dependencies=[Depends(_MANAGE)])
def run_now(workflow_id: str, db: Session = Depends(get_db)) -> WorkflowRunRead:
    """Execute the workflow immediately and return the run result."""
    wf = _get_or_404(db, workflow_id)
    run = run_workflow(db, wf)
    return WorkflowRunRead.from_model(run)


@router.get("/{workflow_id}/runs", response_model=list[WorkflowRunRead])
def list_runs(workflow_id: str, db: Session = Depends(get_db)) -> list[WorkflowRunRead]:
    _get_or_404(db, workflow_id)
    rows = (
        db.query(WorkflowRun)
        .filter(WorkflowRun.workflow_id == uuid.UUID(workflow_id))
        .order_by(WorkflowRun.run_at.desc())
        .limit(20)
        .all()
    )
    return [WorkflowRunRead.from_model(r) for r in rows]

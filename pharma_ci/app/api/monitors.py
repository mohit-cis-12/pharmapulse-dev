"""Saved screens + monitors API (slice 3.1 — P022-S001 / P038-S001).

  * POST   /screens                    — save a screen (validated filter/sort)
  * GET    /screens?entity_type=       — list my saved screens
  * DELETE /screens/{id}               — delete a saved screen
  * POST   /monitors                   — create a monitor (inline or from a screen)
  * GET    /monitors                   — my monitors + last state + recent events
  * POST   /monitors/{id}/run-now      — evaluate immediately (preview-before-enable)
  * POST   /monitors/{id}/pause|resume — toggle scheduling
  * DELETE /monitors/{id}              — delete monitor + its states/events

Everything is owner-scoped: rows are keyed to ``owner_user_id`` (the repo's
user-reference convention) and every read/mutation filters by the auth user.
"""
from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.database import get_db
from app.dependencies import get_current_user, require_section
from app.models.monitors import Monitor, MonitorEvent, MonitorState, SavedScreen
from app.models.user import User
from app.monitors import evaluate
from app.screening.compile import ScreenValidationError, compile_filter
from app.screening.model import SCHEMAS, FilterGroup, SortSpec

router = APIRouter(tags=["monitors"], dependencies=[Depends(require_section("intelligence"))])

_CADENCES = {"hourly", "6h", "daily"}


# ----------------------------- schemas -------------------------------------
class ScreenCreate(BaseModel):
    name: str
    entity_type: str
    filter: dict | None = None
    sort: list[dict] | None = None
    columns: list | None = None


class MonitorCreate(BaseModel):
    name: str
    screen_id: uuid.UUID | None = None
    entity_type: str | None = None
    filter: dict | None = None
    cadence: str = "6h"
    channels: list = Field(default_factory=list)


# ----------------------------- helpers -------------------------------------
def _validate_screen_def(
    entity_type: str, filter_doc: dict | None, sort_docs: list[dict] | None
) -> None:
    """422 unless the filter/sort compile against the entity's schema — a saved
    screen that can't run is worse than no screen."""
    schema = SCHEMAS.get(entity_type)
    if schema is None:
        raise HTTPException(
            status_code=422,
            detail=f"Unknown entity_type {entity_type!r} (known: {', '.join(SCHEMAS)})",
        )
    try:
        parsed = FilterGroup.model_validate(filter_doc) if filter_doc else None
        compile_filter(entity_type, parsed)
        for s in sort_docs or []:
            spec = schema.get(SortSpec.model_validate(s).field)
            if spec is None or not spec.sortable:
                raise HTTPException(status_code=422, detail=f"Sort field {s.get('field')!r} is not sortable")
    except ValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    except ScreenValidationError as exc:
        raise HTTPException(status_code=422, detail=exc.detail)


def _screen_dict(s: SavedScreen) -> dict:
    return {
        "id": str(s.id),
        "name": s.name,
        "entity_type": s.entity_type,
        "filter": s.filter,
        "sort": s.sort,
        "columns": s.columns,
        "created_at": s.created_at,
        "updated_at": s.updated_at,
    }


def _monitor_dict(m: Monitor) -> dict:
    return {
        "id": str(m.id),
        "name": m.name,
        "screen_id": str(m.screen_id) if m.screen_id else None,
        "entity_type": m.entity_type,
        "filter": m.filter,
        "cadence": m.cadence,
        "channels": m.channels or [],
        "status": m.status,
        "last_run_at": m.last_run_at,
        "created_at": m.created_at,
    }


def _owned_monitor(db: Session, user: User, monitor_id: uuid.UUID) -> Monitor:
    m = db.get(Monitor, monitor_id)
    if m is None or m.owner_user_id != user.id:
        raise HTTPException(status_code=404, detail="Monitor not found")
    return m


# ------------------------------ screens ------------------------------------
@router.post("/screens")
def save_screen(
    body: ScreenCreate,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> dict:
    _validate_screen_def(body.entity_type, body.filter, body.sort)
    s = SavedScreen(
        owner_user_id=user.id,
        name=body.name.strip() or "Untitled screen",
        entity_type=body.entity_type,
        filter=body.filter,
        sort=body.sort,
        columns=body.columns,
    )
    db.add(s)
    db.commit()
    db.refresh(s)
    return _screen_dict(s)


@router.get("/screens")
def list_screens(
    entity_type: str | None = None,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> list[dict]:
    stmt = select(SavedScreen).where(SavedScreen.owner_user_id == user.id)
    if entity_type:
        stmt = stmt.where(SavedScreen.entity_type == entity_type)
    rows = db.execute(stmt.order_by(SavedScreen.created_at.desc())).scalars().all()
    return [_screen_dict(s) for s in rows]


@router.delete("/screens/{screen_id}")
def delete_screen(
    screen_id: uuid.UUID,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> dict:
    s = db.get(SavedScreen, screen_id)
    if s is None or s.owner_user_id != user.id:
        raise HTTPException(status_code=404, detail="Screen not found")
    # Monitors keep an inline filter copy, so they survive this delete.
    db.delete(s)
    db.commit()
    return {"deleted": str(screen_id)}


# ------------------------------ monitors -----------------------------------
@router.post("/monitors")
def create_monitor(
    body: MonitorCreate,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> dict:
    if body.cadence not in _CADENCES:
        raise HTTPException(
            status_code=422, detail=f"cadence must be one of {sorted(_CADENCES)}"
        )

    entity_type, filter_doc = body.entity_type, body.filter
    if body.screen_id is not None:
        screen = db.get(SavedScreen, body.screen_id)
        if screen is None or screen.owner_user_id != user.id:
            raise HTTPException(status_code=404, detail="Screen not found")
        # Copy the screen's definition inline (explicit body values win) so
        # the monitor keeps running even if the screen is deleted later.
        entity_type = entity_type or screen.entity_type
        filter_doc = filter_doc if filter_doc is not None else screen.filter
    if not entity_type:
        raise HTTPException(status_code=422, detail="entity_type or screen_id is required")
    _validate_screen_def(entity_type, filter_doc, None)

    m = Monitor(
        owner_user_id=user.id,
        name=body.name.strip() or "Untitled monitor",
        screen_id=body.screen_id,
        entity_type=entity_type,
        filter=filter_doc,
        cadence=body.cadence,
        channels=body.channels or [],
        status="active",
    )
    db.add(m)
    db.commit()
    db.refresh(m)
    return _monitor_dict(m)


@router.get("/monitors")
def list_monitors(
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> list[dict]:
    monitors = db.execute(
        select(Monitor)
        .where(Monitor.owner_user_id == user.id)
        .order_by(Monitor.created_at.desc())
    ).scalars().all()

    out = []
    for m in monitors:
        state = db.execute(
            select(MonitorState)
            .where(MonitorState.monitor_id == m.id)
            .order_by(MonitorState.run_at.desc())
            .limit(1)
        ).scalar_one_or_none()
        events = db.execute(
            select(MonitorEvent)
            .where(MonitorEvent.monitor_id == m.id)
            .order_by(MonitorEvent.run_at.desc(), MonitorEvent.created_at.desc())
            .limit(10)
        ).scalars().all()
        out.append({
            **_monitor_dict(m),
            "last_state": (
                {"run_at": state.run_at, "total": len(state.result_keys or [])}
                if state is not None else None
            ),
            "recent_events": [
                {
                    "id": str(e.id),
                    "kind": e.kind,
                    "entity_key": e.entity_key,
                    "run_at": e.run_at,
                    "detail": e.detail,
                }
                for e in events
            ],
        })
    return out


@router.post("/monitors/{monitor_id}/run-now")
def run_monitor_now(
    monitor_id: uuid.UUID,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> dict:
    m = _owned_monitor(db, user, monitor_id)
    try:
        return evaluate(db, m)
    except ScreenValidationError as exc:
        raise HTTPException(status_code=422, detail=exc.detail)


@router.post("/monitors/{monitor_id}/pause")
def pause_monitor(
    monitor_id: uuid.UUID,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> dict:
    m = _owned_monitor(db, user, monitor_id)
    m.status = "paused"
    db.commit()
    db.refresh(m)
    return _monitor_dict(m)


@router.post("/monitors/{monitor_id}/resume")
def resume_monitor(
    monitor_id: uuid.UUID,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> dict:
    m = _owned_monitor(db, user, monitor_id)
    m.status = "active"
    db.commit()
    db.refresh(m)
    return _monitor_dict(m)


@router.delete("/monitors/{monitor_id}")
def delete_monitor(
    monitor_id: uuid.UUID,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> dict:
    m = _owned_monitor(db, user, monitor_id)
    # States/events reference the monitor logically (no FK) — clean them up.
    db.execute(delete(MonitorState).where(MonitorState.monitor_id == m.id))
    db.execute(delete(MonitorEvent).where(MonitorEvent.monitor_id == m.id))
    db.delete(m)
    db.commit()
    return {"deleted": str(monitor_id)}

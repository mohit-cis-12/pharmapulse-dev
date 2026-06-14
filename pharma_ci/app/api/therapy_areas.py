"""Therapy-area registry API (Plan.txt B14).

  GET    /therapy-areas         — list (read-open; drives the Intelligence filter, A13)
  POST   /therapy-areas         — add a TA (admin)
  PATCH  /therapy-areas/{key}   — edit / enable-disable (admin)
  DELETE /therapy-areas/{key}   — remove a non-default TA (admin)
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import get_db
from app.dependencies import get_current_user, require_admin
from app.models.therapy_area import TherapyArea

router = APIRouter(prefix="/therapy-areas", tags=["therapy-areas"])


class TAItem(BaseModel):
    key: str
    label: str
    ct_gov_query: str | None
    enabled: bool
    is_default: bool
    position: int


class TACreate(BaseModel):
    key: str
    label: str | None = None
    ct_gov_query: str | None = None
    enabled: bool = True


class TAUpdate(BaseModel):
    label: str | None = None
    ct_gov_query: str | None = None
    enabled: bool | None = None
    position: int | None = None


def _item(t: TherapyArea) -> TAItem:
    return TAItem(
        key=t.key, label=t.label, ct_gov_query=t.ct_gov_query,
        enabled=t.enabled, is_default=t.is_default, position=t.position,
    )


@router.get("", response_model=list[TAItem])
def list_therapy_areas(
    enabled_only: bool = False,
    db: Session = Depends(get_db),
    _user=Depends(get_current_user),
) -> list[TAItem]:
    stmt = select(TherapyArea).order_by(TherapyArea.position.asc(), TherapyArea.key.asc())
    if enabled_only:
        stmt = stmt.where(TherapyArea.enabled.is_(True))
    return [_item(t) for t in db.execute(stmt).scalars()]


@router.post("", response_model=TAItem, status_code=201)
def create_therapy_area(
    payload: TACreate, db: Session = Depends(get_db), _admin=Depends(require_admin)
) -> TAItem:
    key = (payload.key or "").strip().upper()
    if not key:
        raise HTTPException(status_code=422, detail="key is required.")
    if db.execute(select(TherapyArea).where(TherapyArea.key == key)).scalar_one_or_none():
        raise HTTPException(status_code=409, detail=f"Therapy area {key} already exists.")
    n = db.execute(select(TherapyArea)).scalars().all()
    t = TherapyArea(
        key=key,
        label=(payload.label or key).strip(),
        ct_gov_query=(payload.ct_gov_query or None),
        enabled=payload.enabled,
        is_default=False,
        position=len(n),
    )
    db.add(t)
    db.commit()
    db.refresh(t)
    from app.audit import record
    record(db, _admin, "therapy_area.create", target=key)
    from app.indications import bump_registry_version
    bump_registry_version()  # drop stale registry caches fleet-wide (P1-A3)
    return _item(t)


def _get(db: Session, key: str) -> TherapyArea:
    t = db.execute(
        select(TherapyArea).where(TherapyArea.key == key.strip().upper())
    ).scalar_one_or_none()
    if t is None:
        raise HTTPException(status_code=404, detail="Therapy area not found.")
    return t


@router.patch("/{key}", response_model=TAItem)
def update_therapy_area(
    key: str, payload: TAUpdate, db: Session = Depends(get_db), _admin=Depends(require_admin)
) -> TAItem:
    t = _get(db, key)
    if payload.label is not None:
        t.label = payload.label.strip() or t.label
    if payload.ct_gov_query is not None:
        t.ct_gov_query = payload.ct_gov_query or None
    if payload.enabled is not None:
        t.enabled = payload.enabled
    if payload.position is not None:
        t.position = payload.position
    db.commit()
    db.refresh(t)
    from app.indications import bump_registry_version
    bump_registry_version()  # drop stale registry caches fleet-wide (P1-A3)
    return _item(t)


@router.delete("/{key}")
def delete_therapy_area(
    key: str, db: Session = Depends(get_db), _admin=Depends(require_admin)
) -> dict:
    t = _get(db, key)
    if t.is_default:
        raise HTTPException(status_code=422, detail="Default therapy areas can be disabled but not deleted.")
    db.delete(t)
    db.commit()
    from app.audit import record
    record(db, _admin, "therapy_area.delete", target=t.key)
    from app.indications import bump_registry_version
    bump_registry_version()  # drop stale registry caches fleet-wide (P1-A3)
    return {"ok": True}

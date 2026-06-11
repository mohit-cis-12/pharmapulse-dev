"""Entity-resolution & symbology API (D10 — P068/P069, slice 2.1).

  * GET  /resolution/queue                  — the ambiguous-mention review queue
  * POST /resolution/queue/{item_id}/decide — merge / new / skip (admin-gated)
  * POST /resolution/resolve                — resolve a mention live
  * GET  /symbology/{scheme}/{external_id}  — external id → canonical entity

All endpoints require a signed-in user; queue decisions additionally require
the ``config.entity_resolution`` permission (admins implicitly pass).
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import get_db
from app.dependencies import get_current_user, require_permission
from app.models.resolution import CanonicalEntity, ResolutionQueueItem
from app.models.user import User
from app.resolution import (
    ENTITY_TYPES,
    merge,
    normalize,
    resolve,
    to_canonical,
)

router = APIRouter(tags=["resolution"], dependencies=[Depends(get_current_user)])

_QUEUE_STATUSES = ("pending", "merged", "new_entity", "skipped")
_ACTIONS = ("merge", "new", "skip")


class QueueItemOut(BaseModel):
    id: str
    mention: str
    entity_type: str
    status: str
    candidates: list[dict]
    context: dict | None = None
    resolved_canonical_id: str | None = None
    created_at: str | None = None
    resolved_at: str | None = None
    resolved_by: str | None = None


class DecideIn(BaseModel):
    action: str  # merge | new | skip
    canonical_id: str | None = None  # required for action=merge


class ResolveIn(BaseModel):
    mention: str
    entity_type: str  # company | asset | trial | person


class ResolveOut(BaseModel):
    entity_id: str
    confidence: float
    method: str


class SymbologyOut(BaseModel):
    canonical_id: str
    entity_type: str
    name: str


def _item_out(i: ResolutionQueueItem) -> QueueItemOut:
    return QueueItemOut(
        id=str(i.id),
        mention=i.mention,
        entity_type=i.entity_type,
        status=i.status,
        candidates=list(i.candidates or []),
        context=i.context,
        resolved_canonical_id=str(i.resolved_canonical_id) if i.resolved_canonical_id else None,
        created_at=i.created_at.isoformat() if i.created_at else None,
        resolved_at=i.resolved_at.isoformat() if i.resolved_at else None,
        resolved_by=i.resolved_by,
    )


def _parse_uuid(value: str, what: str) -> uuid.UUID:
    try:
        return uuid.UUID(str(value))
    except (ValueError, TypeError, AttributeError):
        raise HTTPException(status_code=422, detail=f"Invalid {what}: {value!r}")


@router.get("/resolution/queue", response_model=list[QueueItemOut])
def resolution_queue(
    status: str = Query(default="pending"),
    limit: int = Query(default=100, ge=1, le=500),
    db: Session = Depends(get_db),
) -> list[QueueItemOut]:
    """List review-queue items (newest first) filtered by status."""
    if status not in _QUEUE_STATUSES:
        raise HTTPException(
            status_code=422,
            detail=f"Unknown status: {status!r} (use one of {list(_QUEUE_STATUSES)}).",
        )
    rows = db.execute(
        select(ResolutionQueueItem)
        .where(ResolutionQueueItem.status == status)
        .order_by(ResolutionQueueItem.created_at.desc())
        .limit(limit)
    ).scalars().all()
    return [_item_out(i) for i in rows]


def _provisional_entity(db: Session, item: ResolutionQueueItem) -> CanonicalEntity | None:
    """Locate the provisional entity minted when the item was queued."""
    pid = (item.context or {}).get("provisional_id")
    if pid:
        try:
            ent = db.get(CanonicalEntity, uuid.UUID(str(pid)))
        except (ValueError, TypeError):
            ent = None
        if ent is not None:
            return ent
    # Fallback: the provisional row is the exact identity-key match.
    return db.execute(
        select(CanonicalEntity)
        .where(
            CanonicalEntity.entity_type == item.entity_type,
            CanonicalEntity.name_norm == normalize(item.mention),
        )
        .order_by(CanonicalEntity.created_at)
    ).scalars().first()


@router.post("/resolution/queue/{item_id}/decide", response_model=QueueItemOut)
def decide_queue_item(
    item_id: str,
    payload: DecideIn,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("config.entity_resolution")),
) -> QueueItemOut:
    """Decide an ambiguous mention: merge into a candidate, keep as new, or skip."""
    item = db.get(ResolutionQueueItem, _parse_uuid(item_id, "item id"))
    if item is None:
        raise HTTPException(status_code=404, detail="Queue item not found.")
    if item.status != "pending":
        raise HTTPException(
            status_code=409, detail=f"Item already decided (status={item.status})."
        )
    action = (payload.action or "").strip().lower()
    if action not in _ACTIONS:
        raise HTTPException(
            status_code=422,
            detail=f"Unknown action: {payload.action!r} (use one of {list(_ACTIONS)}).",
        )

    provisional = _provisional_entity(db, item)

    if action == "merge":
        if not payload.canonical_id:
            raise HTTPException(status_code=422, detail="action=merge requires canonical_id.")
        dst_id = _parse_uuid(payload.canonical_id, "canonical_id")
        dst = db.get(CanonicalEntity, dst_id)
        if dst is None:
            raise HTTPException(status_code=404, detail="Target canonical entity not found.")
        if provisional is None:
            raise HTTPException(
                status_code=409, detail="Provisional entity for this item no longer exists."
            )
        # Confidence comes from the frozen candidate evidence when available.
        confidence = next(
            (c.get("score") for c in (item.candidates or [])
             if c.get("canonical_id") == str(dst_id)),
            None,
        )
        try:
            rec = merge(db, provisional.id, dst.id, actor=user.email,
                        confidence=confidence, method="review")
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc))
        item.status = "merged"
        item.resolved_canonical_id = rec.dst_canonical_id
    elif action == "new":
        item.status = "new_entity"
        item.resolved_canonical_id = provisional.id if provisional is not None else None
    else:  # skip — leave the provisional entity as-is, just close the item
        item.status = "skipped"

    item.resolved_at = datetime.now(timezone.utc)
    item.resolved_by = user.email
    db.commit()
    return _item_out(item)


@router.post("/resolution/resolve", response_model=ResolveOut)
def resolve_mention(payload: ResolveIn, db: Session = Depends(get_db)) -> ResolveOut:
    """Run the resolver live for a mention (handy for tools/tests)."""
    entity_type = (payload.entity_type or "").strip().lower()
    if entity_type not in ENTITY_TYPES:
        raise HTTPException(
            status_code=422,
            detail=f"Unknown entity_type: {payload.entity_type!r} (use one of {list(ENTITY_TYPES)}).",
        )
    try:
        result = resolve(db, payload.mention, entity_type)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    db.commit()
    return ResolveOut(**result)


@router.get("/symbology/{scheme}/{external_id}", response_model=SymbologyOut)
def symbology_lookup(
    scheme: str, external_id: str, db: Session = Depends(get_db)
) -> SymbologyOut:
    """External id → canonical entity (e.g. /symbology/NCT/NCT01234567)."""
    ent = to_canonical(db, scheme, external_id)
    if ent is None:
        raise HTTPException(
            status_code=404, detail=f"No symbology mapping for {scheme}:{external_id}."
        )
    return SymbologyOut(canonical_id=str(ent.id), entity_type=ent.entity_type, name=ent.name)

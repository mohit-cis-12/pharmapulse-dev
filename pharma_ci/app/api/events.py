"""Curated event-history API (T4) — the moat surface.

* ``GET  /events``                 — the canonical event timeline (filterable).
* ``POST /events/build``           — (re)build from the structured streams (admin).
* ``POST /events/{id}/validate``   — analyst confirm / correct / flag (audited).

Read-open; build + validate are gated (validate needs a signed-in analyst).
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.database import get_db
from app.dependencies import get_current_user, require_admin, require_section
from app.entitlements import get_visible_indications
from app.events import build_event_history, list_events, validate_event

router = APIRouter(prefix="/events", tags=["events"], dependencies=[Depends(require_section("intelligence"))])


class ValidateRequest(BaseModel):
    action: str  # confirm | correct | flag
    note: str | None = None


@router.get("")
def get_events(
    indication: str | None = Query(default=None),
    type: str | None = Query(default=None),
    validation: str | None = Query(default=None, description="unvalidated|confirmed|corrected|flagged"),
    limit: int = Query(default=100, ge=1, le=300),
    db: Session = Depends(get_db),
    _user=Depends(get_current_user),
    visible=Depends(get_visible_indications)) -> dict:
    """The curated competitive event timeline."""
    rows = list_events(db, visible=visible, indication=indication, event_type=type,
                       validation=validation, limit=limit)
    return {"indication": (indication or "ALL").upper(), "count": len(rows), "events": rows}


@router.post("/build")
def build(
    indication: str | None = Query(default=None),
    db: Session = Depends(get_db),
    _admin=Depends(require_admin),
) -> dict:
    """(Re)build the curated event history from signals + catalysts + trial changes."""
    return {"ok": True, **build_event_history(db, indication)}


@router.post("/{event_id}/validate")
def validate(
    event_id: str,
    body: ValidateRequest,
    db: Session = Depends(get_db),
    user=Depends(get_current_user),
    visible=Depends(get_visible_indications),
) -> dict:
    """Analyst-in-the-loop: confirm / correct / flag an event."""
    return validate_event(db, event_id, body.action, body.note, user, visible=visible)

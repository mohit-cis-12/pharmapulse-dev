"""Shared screening engine API (P017-S001 / P019-S001) + PQL surface (P089-S001).

  * POST /screen                       — run a declarative screen (filter/sort/facets)
  * GET  /screen/schema/{entity_type}  — the filter schema the UI builder renders
  * POST /pql                          — parse a PQL text query, compile + run it
  * GET  /pql/help                     — PQL grammar, per-entity fields/ops, examples
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import get_db
from app.dependencies import get_current_user
from app.models.therapy_area import TherapyArea
from app.models.user import User
from app.pql import PqlError, help_payload, parse_pql
from app.screening.compile import ScreenValidationError
from app.screening.model import FALLBACK_INDICATIONS, SCHEMAS, ScreenRequest
from app.screening.run import run_screen

router = APIRouter(tags=["screening"])


def _indication_values(db: Session) -> list[str]:
    """Enabled therapy-area keys (B14 registry); MASH/AUD/ALD if empty/missing."""
    try:
        keys = db.execute(
            select(TherapyArea.key)
            .where(TherapyArea.enabled.is_(True))
            .order_by(TherapyArea.position.asc(), TherapyArea.key.asc())
        ).scalars().all()
        if keys:
            return list(keys)
    except Exception:  # noqa: BLE001 - registry table may not exist yet
        db.rollback()
    return list(FALLBACK_INDICATIONS)


@router.post("/screen")
def screen(
    req: ScreenRequest,
    db: Session = Depends(get_db),
    _user: User = Depends(get_current_user),
) -> dict:
    try:
        return run_screen(db, req)
    except ScreenValidationError as exc:
        raise HTTPException(status_code=422, detail=exc.detail)


class PqlBody(BaseModel):
    """One PQL text query, e.g. ``trials phase>=2 and indication=MASH``."""

    q: str


@router.post("/pql")
def run_pql(
    body: PqlBody,
    db: Session = Depends(get_db),
    _user: User = Depends(get_current_user),
) -> dict:
    """Parse PQL → ScreenRequest, run it, return both (the compiled request is
    the teaching tool: callers see exactly what their query became)."""
    try:
        req = parse_pql(body.q)
    except PqlError as exc:
        raise HTTPException(status_code=422, detail={"message": exc.message, "position": exc.position})
    try:
        result = run_screen(db, req)
    except ScreenValidationError as exc:
        raise HTTPException(status_code=422, detail=exc.detail)
    return {"request": req.model_dump(mode="json"), "result": result}


@router.get("/pql/help")
def pql_help(_user: User = Depends(get_current_user)) -> dict:
    """The PQL surface: grammar text, per-entity fields+ops, runnable examples."""
    return help_payload()


@router.get("/screen/schema/{entity_type}")
def screen_schema(
    entity_type: str,
    db: Session = Depends(get_db),
    _user: User = Depends(get_current_user),
) -> dict:
    schema = SCHEMAS.get(entity_type)
    if schema is None:
        raise HTTPException(status_code=404, detail=f"Unknown entity_type {entity_type!r}")
    fields = []
    for spec in schema.values():
        values = spec.values
        # The only dynamic enum vocab today is indication (therapy-area registry).
        if spec.type == "enum" and values is None:
            values = _indication_values(db)
        fields.append({
            "name": spec.name,
            "label": spec.label,
            "type": spec.type,
            "ops": list(spec.ops),
            "values": values,
            "sortable": spec.sortable,
            "facetable": spec.facetable,
            "default_visible": spec.default_visible,
        })
    return {"entity_type": entity_type, "fields": fields}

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
from app.dependencies import get_current_user, require_section
from app.entitlements import ALL, get_visible_indications
from app.models.user import User
from app.pql import PqlError, help_payload, parse_pql
from app.screening.compile import ScreenValidationError
from app.screening.model import SCHEMAS, ScreenRequest
from app.screening.run import run_screen

router = APIRouter(tags=["screening"], dependencies=[Depends(require_section("intelligence"))])


def _indication_values(db: Session, visible=ALL) -> list[str]:
    """Enabled therapy-area keys via the single cached registry accessor (P1-C7) —
    the screener's ``indication`` facet vocab follows the registry, so a newly-enabled
    indication is filterable and a disabled one drops out, with no deploy. Tenant-scoped
    (mechanism #1): a tenant's filter builder only offers its entitled keys (no-op for ALL)."""
    from app import indications
    keys = indications.get_enabled_keys(db)
    return keys if visible is ALL else [k for k in keys if k in visible]


@router.post("/screen")
def screen(
    req: ScreenRequest,
    db: Session = Depends(get_db),
    _user: User = Depends(get_current_user),
    visible=Depends(get_visible_indications),
) -> dict:
    try:
        return run_screen(db, req, visible)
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
    visible=Depends(get_visible_indications),
) -> dict:
    """Parse PQL → ScreenRequest, run it, return both (the compiled request is
    the teaching tool: callers see exactly what their query became)."""
    try:
        req = parse_pql(body.q)
    except PqlError as exc:
        raise HTTPException(status_code=422, detail={"message": exc.message, "position": exc.position})
    try:
        result = run_screen(db, req, visible)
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
    visible=Depends(get_visible_indications),
) -> dict:
    schema = SCHEMAS.get(entity_type)
    if schema is None:
        raise HTTPException(status_code=404, detail=f"Unknown entity_type {entity_type!r}")
    fields = []
    for spec in schema.values():
        values = spec.values
        # The only dynamic enum vocab today is indication (therapy-area registry),
        # scoped to the caller's entitlement so the filter builder can't offer keys
        # the tenant can't see (mechanism #1; no-op for ALL).
        if spec.type == "enum" and values is None:
            values = _indication_values(db, visible)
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

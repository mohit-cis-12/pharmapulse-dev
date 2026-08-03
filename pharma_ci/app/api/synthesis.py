"""Synthesis API (Plan.txt v3.0 step A2) — the grounded "So What?" brief.

  POST /synthesis   — synthesize KEY DEVELOPMENTS → IMPLICATIONS → ACTIONS for a
                      scope (one competitor entity, or a whole indication).

The entity-scoped convenience route ``GET /entities/{type}/{name}/synthesis``
lives on the entities router (so it sits next to the entity detail + battlecard).

Read-open to any signed-in user — generation only reads the corpus.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.watchlist import get_user_assets
from app.database import get_db
from app.dependencies import get_current_user, require_section
from app.entitlements import get_visible_indications
from app.models.user import User
from app.synthesis import synthesize

router = APIRouter(prefix="/synthesis", tags=["synthesis"], dependencies=[Depends(require_section("intelligence"))])


class SynthesisRequest(BaseModel):
    scope_type: str = Field(description='"entity" or "indication"')
    scope_value: str
    entity_type: str | None = Field(
        default=None, description="company / product / molecule (entity scope only)"
    )
    days: int = Field(default=30, ge=1, le=365)
    my_assets: list[str] | None = None


@router.post("")
def create_synthesis(
    payload: SynthesisRequest,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
    visible=Depends(get_visible_indications),
) -> dict:
    """Generate a grounded "So What?" brief for the requested scope.

    When the request omits ``my_assets``, the caller's saved "My Assets" list
    (Plan.txt A5) is used so implications are framed against their programs.
    Tenant-scoped (K5.01): the brief is generated only from entitled coverage."""
    assets = payload.my_assets if payload.my_assets else get_user_assets(db, user.id)
    return synthesize(
        db,
        scope_type=payload.scope_type,
        scope_value=payload.scope_value,
        entity_type=payload.entity_type,
        days=payload.days,
        my_assets=assets,
        visible=visible,
    )

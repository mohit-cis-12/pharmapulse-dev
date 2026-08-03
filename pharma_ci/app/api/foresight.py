"""Foresight API (P5) — the ask-anything agent + scenario simulator.

* ``POST /foresight/ask``      — route a question to forecast / scenario / narrative.
* ``POST /foresight/scenario`` — a grounded 'what if {event} → {asset}' analysis.

Open to any signed-in user (read-only reasoning). My-assets defaults to the
caller's saved list when not supplied.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.database import get_db
from app.dependencies import get_current_user, require_admin, require_section
from app.entitlements import get_visible_indications
from app.foresight import ask, emit_position_signals, position, scan_threats, scenario

router = APIRouter(prefix="/foresight", tags=["foresight"], dependencies=[Depends(require_section("intelligence"))])


def _default_assets(db: Session, user, supplied: list[str]) -> list[str]:
    if supplied:
        return supplied
    try:
        from app.api.watchlist import get_user_assets

        return get_user_assets(db, user.id)
    except Exception:  # noqa: BLE001
        return []


class AskRequest(BaseModel):
    question: str
    my_assets: list[str] = Field(default_factory=list)


class ScenarioRequest(BaseModel):
    asset: str
    event: str = ""
    my_assets: list[str] = Field(default_factory=list)


@router.post("/ask")
def foresight_ask(
    body: AskRequest,
    db: Session = Depends(get_db),
    user=Depends(get_current_user),
) -> dict:
    """Ask the foresight agent anything — it routes to the right grounded tool."""
    return ask(db, question=body.question, my_assets=_default_assets(db, user, body.my_assets))


@router.post("/scenario")
def foresight_scenario(
    body: ScenarioRequest,
    db: Session = Depends(get_db),
    user=Depends(get_current_user),
) -> dict:
    """Grounded 'what if' scenario for a hypothetical event on an asset."""
    return scenario(db, asset=body.asset, event=body.event,
                    my_assets=_default_assets(db, user, body.my_assets))


# ── Position watch + ahead-of-time alerting (T3) ─────────────────────────────────
class ScanRequest(BaseModel):
    assets: list[str] = Field(default_factory=list)
    lead_days: int = 120


@router.get("/position/{asset}")
def foresight_position(
    asset: str,
    db: Session = Depends(get_db),
    _user=Depends(get_current_user),
    visible=Depends(get_visible_indications),
) -> dict:
    """My asset's standing vs its competitive set + nearest upcoming threats.

    The indication is derived from the asset NAME in the path, so without scoping a member
    could name any rival asset and read that indication's competitive set and calendar."""
    return position(db, asset, visible=visible)


@router.get("/threats")
def foresight_threats(
    db: Session = Depends(get_db),
    user=Depends(get_current_user),
    visible=Depends(get_visible_indications),
) -> dict:
    """Upcoming competitor catalysts threatening the caller's My Assets, scored."""
    assets = _default_assets(db, user, [])
    return {
        "my_assets": assets,
        "threats": scan_threats(db, assets, visible=visible) if assets else {},
    }


@router.post("/threats/scan")
def foresight_scan(
    body: ScanRequest,
    db: Session = Depends(get_db),
    user=Depends(get_current_user),
    _admin=Depends(require_admin),
) -> dict:
    """Emit ahead-of-time threat signals (surface in the bell) for the given/My Assets (admin)."""
    assets = body.assets or _default_assets(db, user, [])
    if not assets:
        return {"emitted": 0, "assets": [], "note": "No My Assets set and none provided."}
    return emit_position_signals(db, assets, lead_days=body.lead_days)

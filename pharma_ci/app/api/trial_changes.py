"""Trial Change Intelligence API (Phase 3).

  * GET /trials/{nct}/changes        — the per-trial change timeline (trajectory)
  * GET /feed/{indication}/trial-changes — material trial changes for a feed
  * GET /assets/{asset}/trial-activity   — roll-up of changes by asset
  * POST /trials/{nct}/detect-changes    — on-demand: pull CT.gov history now
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.database import get_db
from app.dependencies import get_current_user
from app.entitlements import get_visible_indications, require_indication_visible
from app.models.trial_change import TrialChange
from app.models.user import User
from app.scope_gateway import scope_query

# Router-level auth: the write routes here are permission-gated, but the GET
# reads were left open — same forgotten-auth gap as /sources. With the backend on
# a public tunnel and no global auth middleware, that exposed feed config, keyword
# rules, filters, trial-change data and recipient emails to anyone. Every one of
# these is called by the authed frontend (request() sends the bearer), and the
# sibling /trials/{nct} page already requires auth, so gating the whole router is
# correct and non-breaking.
router = APIRouter(
    tags=["trial-changes"],
    dependencies=[Depends(get_current_user)],
)


class ChangeOut(BaseModel):
    id: str
    nct_id: str
    indication: str | None = None
    asset: str | None = None
    sponsor: str | None = None
    title: str | None = None
    field: str
    old_value: str | None = None
    new_value: str | None = None
    magnitude: str | None = None
    direction: str | None = None
    materiality: int
    so_what: str | None = None
    version_from: int | None = None
    version_to: int | None = None
    version_from_date: str | None = None
    version_to_date: str | None = None


def _out(c: TrialChange) -> ChangeOut:
    return ChangeOut(
        id=str(c.id), nct_id=c.nct_id, indication=c.indication, asset=c.asset,
        sponsor=c.sponsor, title=c.title, field=c.field, old_value=c.old_value,
        new_value=c.new_value, magnitude=c.magnitude, direction=c.direction,
        materiality=c.materiality, so_what=c.so_what,
        version_from=c.version_from, version_to=c.version_to,
        version_from_date=c.version_from_date.isoformat() if c.version_from_date else None,
        version_to_date=c.version_to_date.isoformat() if c.version_to_date else None,
    )


@router.get("/trials/{nct}/changes", response_model=list[ChangeOut])
def trial_changes(
    nct: str,
    db: Session = Depends(get_db),
    visible=Depends(get_visible_indications),
) -> list[ChangeOut]:
    stmt = scope_query(
        select(TrialChange).where(TrialChange.nct_id == nct.upper()),
        "TrialChange", visible,
    ).order_by(TrialChange.version_to_date.desc().nullslast(),
               TrialChange.materiality.desc())
    return [_out(c) for c in db.execute(stmt).scalars().all()]


@router.get("/feed/{indication}/trial-changes", response_model=list[ChangeOut])
def feed_trial_changes(
    indication: str,
    db: Session = Depends(get_db),
    min_materiality: int = Query(default=0, ge=0, le=100),
    limit: int = Query(default=50, ge=1, le=200),
    visible=Depends(get_visible_indications),
) -> list[ChangeOut]:
    # This route mirrors feed.py's /feed/{indication} shape but lives on a different
    # router, so it never inherited that router's entitlement check.
    key = indication.upper()
    require_indication_visible(visible, key)
    rows = db.execute(
        select(TrialChange)
        .where(
            TrialChange.indication == key,
            TrialChange.materiality >= min_materiality,
        )
        .order_by(TrialChange.version_to_date.desc().nullslast(),
                  TrialChange.materiality.desc())
        .limit(limit)
    ).scalars().all()
    return [_out(c) for c in rows]


class AssetActivity(BaseModel):
    asset: str
    total_changes: int
    by_field: dict[str, int]
    terminations: int
    slips: int
    site_adds: int
    changes: list[ChangeOut]


@router.get("/assets/{asset}/trial-activity", response_model=AssetActivity)
def asset_trial_activity(
    asset: str,
    db: Session = Depends(get_db),
    visible=Depends(get_visible_indications),
) -> AssetActivity:
    # An asset can run in several indications; the rollup counts only the entitled ones.
    stmt = scope_query(
        select(TrialChange).where(func.lower(TrialChange.asset) == asset.lower()),
        "TrialChange", visible,
    ).order_by(TrialChange.version_to_date.desc().nullslast())
    rows = db.execute(stmt).scalars().all()
    by_field: dict[str, int] = {}
    for c in rows:
        by_field[c.field] = by_field.get(c.field, 0) + 1
    return AssetActivity(
        asset=asset,
        total_changes=len(rows),
        by_field=by_field,
        terminations=sum(1 for c in rows if c.field == "status" and (c.new_value or "").upper() in {"TERMINATED", "WITHDRAWN", "SUSPENDED"}),
        slips=sum(1 for c in rows if c.direction == "slip"),
        site_adds=sum(1 for c in rows if c.field == "sites" and c.direction == "add"),
        changes=[_out(c) for c in rows],
    )


@router.post("/trials/{nct}/detect-changes")
def detect_changes_now(
    nct: str,
    db: Session = Depends(get_db),
    indication: str | None = Query(default=None),
    asset: str | None = Query(default=None),
    _user: User = Depends(get_current_user),
    visible=Depends(get_visible_indications),
) -> dict:
    """On-demand: pull CT.gov history for this trial and persist any changes."""
    # The caller chooses the indication the persisted rows are tagged with, so it has to
    # be one they hold -- otherwise a restricted member could write into another feed.
    if indication:
        require_indication_visible(visible, indication.upper())
    from app.trial_history import record_changes_for_trial
    try:
        n = record_changes_for_trial(db, nct.upper(), indication=indication, asset=asset)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=f"CT.gov history fetch failed: {exc}")
    return {"nct_id": nct.upper(), "new_changes": n}

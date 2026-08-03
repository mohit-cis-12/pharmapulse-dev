"""Investigator / KOL function page API (slice 3.4 — P027-S001 / P020-S001).

  * GET  /investigators/{name}  — the composed investigator-page payload: the
    profile row from the ``investigator_profiles`` projection, the trials they
    investigate (``trial_investigators`` joined to ``landscape_trials``,
    newest first) and their top co-investigators by shared trials. The page
    the KOL screener's rows drill into — closes the "KOL panel → nowhere" gap.
  * POST /investigators/refresh — rebuild the projection from
    ``trial_investigators`` (admin only; also runs on every landscape sync).
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.database import get_db
from app.dependencies import get_current_user, require_admin, require_section
from app.entitlements import ALL, get_visible_indications, scope_trials
from app.investigator_profiles import refresh_investigator_profiles
from app.models.intelligence import (
    InvestigatorProfile,
    LandscapeTrial,
    TrialInvestigator,
)
from app.models.user import User

router = APIRouter(prefix="/investigators", tags=["investigators"], dependencies=[Depends(require_section("intelligence"))])


@router.post("/refresh")
def refresh(
    db: Session = Depends(get_db),
    _admin: User = Depends(require_admin),
) -> dict:
    """Rebuild the investigator_profiles projection (admin only)."""
    return {"ok": True, "profiles": refresh_investigator_profiles(db)}


@router.get("/{name}")
def investigator_page(
    name: str,
    db: Session = Depends(get_db),
    _user: User = Depends(get_current_user),
    visible=Depends(get_visible_indications),
) -> dict:
    """The composed investigator-page payload for one person (404 if unknown).

    ``name`` matches the display name or the normalized name,
    case-insensitively, so both screener rows (display_name) and graph keys
    (name_norm) drill straight in.

    Tenant-scoped (mechanism #1): the trials this KOL runs, the co-investigator
    counts and the profile's indication list are all filtered to ``visible`` — a
    tenant sees only the entitled slice of the investigator's footprint, never
    that they also run trials in unentitled indications. No-op for ALL.
    """
    needle = (name or "").strip().lower()
    profile = db.execute(
        select(InvestigatorProfile)
        .where(
            or_(
                InvestigatorProfile.name_norm == needle,
                func.lower(InvestigatorProfile.display_name) == needle,
            )
        )
        .limit(1)
    ).scalars().first()
    if profile is None:
        raise HTTPException(status_code=404, detail=f"Unknown investigator: {name}")

    # Their trials, newest first (delete-then-insert in the sync keeps one row
    # per (nct, person); the seen-set is belt-and-braces against re-sync races).
    trial_rows = db.execute(
        scope_trials(
            select(TrialInvestigator, LandscapeTrial)
            .join(LandscapeTrial, LandscapeTrial.nct_id == TrialInvestigator.nct_id)
            .where(TrialInvestigator.name_norm == profile.name_norm),
            visible,
        ).order_by(LandscapeTrial.start_date.desc().nullslast(), LandscapeTrial.nct_id.asc())
    ).all()
    seen: set[str] = set()
    trials = []
    for ti, t in trial_rows:
        if t.nct_id in seen:
            continue
        seen.add(t.nct_id)
        trials.append({
            "nct_id": t.nct_id,
            "title": t.title,
            "phase": t.phase,
            "status": t.status,
            "indication": t.indication,
            "role": ti.role,
            "start_date": t.start_date.isoformat() if t.start_date else None,
        })

    # Top co-investigators: everyone else on this person's NCTs, ranked by the
    # number of trials shared (the 1-hop `investigates` neighborhood, P074).
    my_ncts = select(TrialInvestigator.nct_id).where(
        TrialInvestigator.name_norm == profile.name_norm
    )
    if visible is not ALL:
        # Count co-investigators only over the entitled trials (join to the scoped
        # LandscapeTrial so a shared trial in an unentitled indication isn't counted).
        my_ncts = scope_trials(
            my_ncts.join(LandscapeTrial, LandscapeTrial.nct_id == TrialInvestigator.nct_id),
            visible,
        )
    shared = func.count(func.distinct(TrialInvestigator.nct_id))
    co_rows = db.execute(
        select(TrialInvestigator.name_norm, func.max(TrialInvestigator.name), shared)
        .where(
            TrialInvestigator.nct_id.in_(my_ncts),
            TrialInvestigator.name_norm != profile.name_norm,
        )
        .group_by(TrialInvestigator.name_norm)
        .order_by(shared.desc(), TrialInvestigator.name_norm.asc())
        .limit(10)
    ).all()

    return {
        "profile": {
            "name": profile.display_name,
            "name_norm": profile.name_norm,
            "affiliation": profile.affiliation,
            "trial_count": profile.trial_count,
            "max_phase_rank": profile.max_phase_rank,
            "indications": [
                i for i in (profile.indications or [])
                if visible is ALL or i in visible
            ],
            "sponsors": profile.sponsors or [],
            "centrality": profile.centrality,
            "last_trial_start": (
                profile.last_trial_start.isoformat() if profile.last_trial_start else None
            ),
            "updated_at": profile.updated_at.isoformat() if profile.updated_at else None,
        },
        "trials": trials,
        "co_investigators": [
            {"name": display or norm, "shared_trials": int(n)}
            for norm, display, n in co_rows
        ],
    }

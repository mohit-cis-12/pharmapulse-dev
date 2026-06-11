"""Trial function page API (P026-S001).

  * GET /trials/{nct} — the composed trial page payload: header fields from
    ``landscape_trials``, the status timeline, investigators, the newest
    ``trial_versions`` snapshot (outcomes/eligibility/sites) and a summary of
    the trial's change history. Complements GET /trials/{nct}/changes (the
    full diff timeline lives in trial_changes.py).
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import get_db
from app.dependencies import get_current_user
from app.models.intelligence import LandscapeTrial, TrialInvestigator, TrialStatusHistory
from app.models.trial_change import TrialChange, TrialVersion
from app.models.user import User

router = APIRouter(tags=["trial-page"])


class TrialOut(BaseModel):
    nct_id: str
    title: str | None = None
    indication: str | None = None
    asset: str | None = None
    moa_class: str | None = None
    sponsor: str | None = None
    phase: str | None = None
    phase_rank: int | None = None
    status: str | None = None
    enrollment: int | None = None
    locations_count: int | None = None
    start_date: str | None = None
    primary_completion_date: str | None = None
    completion_date: str | None = None
    url: str | None = None
    last_synced_at: str | None = None


class StatusHistoryOut(BaseModel):
    status: str | None = None
    phase_rank: int | None = None
    recorded_at: str | None = None


class InvestigatorOut(BaseModel):
    name: str
    affiliation: str | None = None
    role: str | None = None


class LatestVersionOut(BaseModel):
    version_no: int
    version_date: str | None = None
    primary_outcomes: list[str] | None = None
    # Snapshot stores the age band as min_age/max_age (see trial_diff.py),
    # surfaced here as one eligibility object.
    eligibility: dict | None = None
    sites: list[dict] | None = None


class ChangesSummaryOut(BaseModel):
    total: int
    material: int
    last_change_date: str | None = None


class TrialPageOut(BaseModel):
    trial: TrialOut
    status_history: list[StatusHistoryOut]
    investigators: list[InvestigatorOut]
    latest_version: LatestVersionOut | None = None
    changes_summary: ChangesSummaryOut


def _latest_version_out(v: TrialVersion | None) -> LatestVersionOut | None:
    if v is None:
        return None
    snap = v.snapshot or {}
    eligibility = {"min_age": snap.get("min_age"), "max_age": snap.get("max_age")}
    if eligibility["min_age"] is None and eligibility["max_age"] is None:
        eligibility = None
    return LatestVersionOut(
        version_no=v.version_no,
        version_date=v.version_date.isoformat() if v.version_date else None,
        primary_outcomes=snap.get("primary_outcomes"),
        eligibility=eligibility,
        sites=snap.get("sites"),
    )


@router.get("/trials/{nct}", response_model=TrialPageOut)
def trial_page(
    nct: str,
    db: Session = Depends(get_db),
    _user: User = Depends(get_current_user),
) -> TrialPageOut:
    """The composed trial-page payload for one NCT (404 if untracked)."""
    nct = nct.upper()
    trial = db.execute(
        select(LandscapeTrial).where(LandscapeTrial.nct_id == nct)
    ).scalars().first()
    if trial is None:
        raise HTTPException(status_code=404, detail=f"Unknown trial: {nct}")

    history = db.execute(
        select(TrialStatusHistory)
        .where(TrialStatusHistory.nct_id == nct)
        .order_by(TrialStatusHistory.recorded_at.asc())
    ).scalars().all()

    investigators = db.execute(
        select(TrialInvestigator)
        .where(TrialInvestigator.nct_id == nct)
        .order_by(TrialInvestigator.name.asc())
    ).scalars().all()

    latest = db.execute(
        select(TrialVersion)
        .where(TrialVersion.nct_id == nct)
        .order_by(TrialVersion.version_no.desc())
        .limit(1)
    ).scalars().first()

    change_rows = db.execute(
        select(TrialChange.materiality, TrialChange.version_to_date)
        .where(TrialChange.nct_id == nct)
    ).all()
    change_dates = [d for _, d in change_rows if d is not None]

    return TrialPageOut(
        trial=TrialOut(
            nct_id=trial.nct_id,
            title=trial.title,
            indication=trial.indication,
            asset=trial.asset,
            moa_class=trial.moa_class,
            sponsor=trial.sponsor_norm or trial.sponsor_raw,
            phase=trial.phase,
            phase_rank=trial.phase_rank,
            status=trial.status,
            enrollment=trial.enrollment,
            locations_count=trial.locations_count,
            start_date=trial.start_date.isoformat() if trial.start_date else None,
            primary_completion_date=(
                trial.primary_completion_date.isoformat()
                if trial.primary_completion_date else None
            ),
            completion_date=trial.completion_date.isoformat() if trial.completion_date else None,
            url=trial.url,
            last_synced_at=trial.last_synced_at.isoformat() if trial.last_synced_at else None,
        ),
        status_history=[
            StatusHistoryOut(
                status=h.status,
                phase_rank=h.phase_rank,
                recorded_at=h.recorded_at.isoformat() if h.recorded_at else None,
            )
            for h in history
        ],
        investigators=[
            InvestigatorOut(name=i.name, affiliation=i.affiliation, role=i.role)
            for i in investigators
        ],
        latest_version=_latest_version_out(latest),
        changes_summary=ChangesSummaryOut(
            total=len(change_rows),
            material=sum(1 for m, _ in change_rows if (m or 0) >= 50),
            last_change_date=max(change_dates).isoformat() if change_dates else None,
        ),
    )

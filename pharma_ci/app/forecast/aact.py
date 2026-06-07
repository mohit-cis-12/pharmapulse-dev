"""AACT-style historical trial corpus (free, via the CT.gov v2 API).

AACT (the Aggregate Analysis of ClinicalTrials.gov) hosts the full CT.gov history
but needs a free account to query. We pull the *same underlying data* directly
from the public CT.gov v2 API (no account) — a broad, representative sample of
interventional drug trials across all conditions — and store it in
``historical_trials``. This gives the outcome model a large, less-biased training
population (vs the few hundred tracked competitive trials) and a representative
base for calibration.

Reuses the parsing helpers from ``app.clinicaltrials_landscape`` so a study is
normalized identically to the tracked landscape (asset, phase, status, sponsor).
``sync_historical`` is admin-triggered and capped to keep API load reasonable.
The AACT hosted Postgres remains an optional richer source behind this same table
if credentials are later supplied.
"""
from __future__ import annotations

import logging

import httpx
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.clinicaltrials_landscape import _PHASE_RANK, _clean_asset, _lead_asset
from app.forecast.priors import map_to_ta_area
from app.models.forecast import HistoricalTrial
from app.moa import classify_moa

logger = logging.getLogger(__name__)

_API = "https://clinicaltrials.gov/api/v2/studies"
_TIMEOUT = 30.0


def _parse(study: dict) -> dict | None:
    proto = study.get("protocolSection", {})
    ident = proto.get("identificationModule", {})
    status_mod = proto.get("statusModule", {})
    design = proto.get("designModule", {})
    arms = proto.get("armsInterventionsModule", {})
    sponsor_mod = proto.get("sponsorCollaboratorsModule", {})
    cond_mod = proto.get("conditionsModule", {})

    nct = ident.get("nctId")
    if not nct:
        return None
    phases = design.get("phases") or []
    phase_rank = max((_PHASE_RANK.get(p, 0) for p in phases), default=0)
    if phase_rank < 1:
        return None
    raw_asset = _lead_asset(arms.get("interventions") or [])
    if not raw_asset:
        return None
    asset, asset_norm = _clean_asset(raw_asset)
    conditions = cond_mod.get("conditions") or []
    cond = conditions[0] if conditions else None
    title = ident.get("briefTitle") or ""
    enroll = (design.get("enrollmentInfo") or {}).get("count")
    return {
        "nct_id": nct,
        "asset": asset,
        "asset_norm": asset_norm or None,
        "phase_rank": phase_rank,
        "status": status_mod.get("overallStatus"),
        "condition": (cond or "")[:512] or None,
        "indication": map_to_ta_area(" ".join(conditions)),
        "moa_class": classify_moa(asset, extra=title),
        "sponsor_raw": (sponsor_mod.get("leadSponsor") or {}).get("name"),
        "enrollment": int(enroll) if isinstance(enroll, int) else None,
        "source": "ctgov_v2",
    }


def sync_historical(db: Session, max_trials: int = 3000) -> dict:
    """Pull a broad sample of interventional drug trials → ``historical_trials``.

    Mix of resolved + ongoing statuses so advancement (asset reached a higher
    phase) and termination labels can both be derived downstream. Upserts by nct_id.
    """
    fetched = stored = 0
    page_token: str | None = None
    seen: set[str] = set()
    while fetched < max_trials:
        params = {
            "filter.advanced": "AREA[StudyType]INTERVENTIONAL",
            "query.intr": "drug",
            "sort": "LastUpdatePostDate:desc",
            "pageSize": str(min(100, max_trials - fetched)),
            "countTotal": "false",
        }
        if page_token:
            params["pageToken"] = page_token
        try:
            resp = httpx.get(_API, params=params, timeout=_TIMEOUT, headers={"Accept": "application/json"})
            resp.raise_for_status()
        except Exception as exc:  # noqa: BLE001
            logger.warning("historical sync page failed (%s) — stopping", exc)
            break
        data = resp.json()
        studies = data.get("studies") or []
        for s in studies:
            fetched += 1
            row = _parse(s)
            if not row or not row["asset_norm"] or row["nct_id"] in seen:
                continue
            seen.add(row["nct_id"])
            existing = db.execute(
                select(HistoricalTrial).where(HistoricalTrial.nct_id == row["nct_id"])
            ).scalar_one_or_none()
            if existing is None:
                db.add(HistoricalTrial(**row))
                stored += 1
            else:
                for k, v in row.items():
                    setattr(existing, k, v)
        page_token = data.get("nextPageToken")
        if not page_token or not studies:
            break
    db.commit()
    logger.info("historical sync: fetched %s, stored %s new", fetched, stored)
    return {"fetched": fetched, "stored_new": stored}


def historical_stats(db: Session) -> dict:
    total = db.execute(select(func.count()).select_from(HistoricalTrial)).scalar() or 0
    by_phase = db.execute(
        select(HistoricalTrial.phase_rank, func.count()).group_by(HistoricalTrial.phase_rank)
    ).all()
    by_status = db.execute(
        select(HistoricalTrial.status, func.count()).group_by(HistoricalTrial.status)
    ).all()
    return {
        "total": total,
        "by_phase": {str(r[0]): r[1] for r in by_phase},
        "by_status": {(r[0] or "?"): r[1] for r in by_status},
    }

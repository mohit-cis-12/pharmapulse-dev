"""Position-watch threat radar API (slice 3.3 — D06 P042 S001).

"What threatens us?" — the caller's My Assets (the same reserved-Watchlist
storage GET/PUT /me/assets uses) crossed with upcoming rival catalysts. For
each my-asset, rivals are the live ``competes_with`` neighbors in the
knowledge graph (both directions, read-through P037); a rival's upcoming
scheduled catalyst becomes a scored threat item, ranked so the most material
incoming event reads first.

  GET /position-watch?days=90 — {my_assets, threats[], generated_at}

Threat score (0–100), as implemented::

    threat_score = magnitude × proximity × pos_factor      (capped at 100)

    magnitude:  the catalyst's stored impact.magnitude (app.catalyst_impact),
                computed on the fly — not persisted — when missing
    proximity:  1.0 (flat for the MVP; the ?days horizon already bounds how
                far out a threat can be — a decay slot kept explicit for V2)
    pos_factor: 0.5 + PoS/2 where PoS is the rival's quick reference-class
                advancement rate (app.forecast.refclass over the rival's lead
                trial moa/indication/phase). Uncomputable/sparse PoS defaults
                to 0.5 → factor 0.75, so a credible rival (high PoS) scores up
                to 1.0× and a long shot floors at 0.5× — the score never
                zeroes out on missing forecast data.
"""
from __future__ import annotations

import logging
from datetime import date, datetime, timedelta, timezone

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.watchlist import get_user_assets
from app.catalyst_impact import competing_neighbors, compute_impact
from app.database import get_db
from app.dependencies import get_current_user, require_section
from app.entitlements import get_visible_indications
from app.models.intelligence import Catalyst, LandscapeTrial
from app.models.user import User
from app.scope_gateway import scope_query

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/position-watch", tags=["position-watch"], dependencies=[Depends(require_section("intelligence"))])

_MAX_THREATS = 50
_DEFAULT_POS = 0.5  # no computable reference class → coin-flip prior


def _rival_pos(db: Session, rival_low: str, cache: dict[str, float | None]) -> float | None:
    """Quick reference-class PoS for a rival via its lead (max-phase) trial.

    Backs the pos_factor in the threat formula: refclass.match over the lead
    trial's {moa_class, indication, phase_rank}. Returns None (→ the 0.5
    default) when the rival has no landscape trial, the cohort is empty, or
    anything at all goes wrong — a forecast hiccup must never 500 the radar.
    """
    if rival_low in cache:
        return cache[rival_low]
    pos: float | None = None
    try:
        from app.forecast.refclass import match

        # scope: internal — this LandscapeTrial read is a forecast PoS computation
        # (the rival's lead trial feeds refclass.match's market-wide reference class);
        # it derives a single PoS number and exposes NO trial rows/fields to the
        # response, so it is intentionally not tenant-scoped (a reviewed decision —
        # scoping it would corrupt the reference-class prior). Mechanism #1 / r4.
        lead = db.execute(
            select(LandscapeTrial)
            .where(func.lower(LandscapeTrial.asset_norm) == rival_low)
            .order_by(LandscapeTrial.phase_rank.desc().nullslast())
            .limit(1)
        ).scalars().first()
        if lead is not None:
            ref = match(db, {
                "moa_class": lead.moa_class,
                "indication": lead.indication,
                "phase_rank": lead.phase_rank,
            })
            if ref.get("n") and ref.get("rate") is not None:
                pos = float(ref["rate"])
    except Exception as exc:  # noqa: BLE001 — refclass/forecast tables optional
        logger.debug("rival PoS lookup failed for %r: %s", rival_low, exc)
    cache[rival_low] = pos
    return pos


def _catalyst_payload(c: Catalyst) -> dict:
    return {
        "id": str(c.id),
        "title": c.title,
        "catalyst_type": c.catalyst_type,
        "event_date": c.event_date.isoformat() if c.event_date else None,
        "date_precision": c.date_precision,
        "window_start": c.window_start.isoformat() if c.window_start else None,
        "window_end": c.window_end.isoformat() if c.window_end else None,
        "nct_id": c.nct_id,
        "indication": c.indication,
    }


@router.get("")
def position_watch(
    days: int = Query(default=90, ge=1, le=365, description="Catalyst horizon in days"),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
    visible=Depends(get_visible_indications),
) -> dict:
    """The caller's positions vs incoming rival catalysts, ranked by threat.

    Threats are (my_asset × rival catalyst) pairs: rival = live competes_with
    graph neighbor, catalyst = that rival's upcoming scheduled event within
    ``days``, matched case-insensitively on asset name. Scored per the module
    docstring, sorted descending, capped at 50.
    """
    my_assets = get_user_assets(db, user.id)
    today = date.today()
    threats: list[dict] = []

    if my_assets:
        # The `# scope: internal` note above covers the LandscapeTrial PoS read, which only
        # yields a number. It does NOT cover this select: _catalyst_payload returns the
        # catalyst's title, indication and NCT verbatim to the caller, so it must be scoped.
        cat_stmt = select(Catalyst).where(
            Catalyst.status == "scheduled",
            Catalyst.event_date >= today,
            Catalyst.event_date <= today + timedelta(days=days),
            Catalyst.asset.isnot(None),
        )
        cats = db.execute(scope_query(cat_stmt, "Catalyst", visible)).scalars().all()
        pos_cache: dict[str, float | None] = {}
        neighbor_cache: dict[str, list] = {}  # memoizes compute_impact's graph reads

        for ma in my_assets:
            mal = ma.strip().lower()
            rivals = competing_neighbors(db, ma)  # defensive: [] on any failure
            if not rivals:
                continue
            # lowered name (canonical key AND display label) → display name
            rival_names: dict[str, str] = {}
            for r in rivals:
                for low in (r["key"], (r["asset"] or "").strip().lower()):
                    if low and low != mal:
                        rival_names[low] = r["asset"]

            for c in cats:
                cal = (c.asset or "").strip().lower()
                rival = rival_names.get(cal)
                if rival is None:
                    continue
                impact = c.impact if isinstance(c.impact, dict) else None
                if impact is None or impact.get("magnitude") is None:
                    try:  # on-the-fly (read-only — recompute_all persists, GET doesn't)
                        impact = compute_impact(db, c, _neighbor_cache=neighbor_cache)
                    except Exception as exc:  # noqa: BLE001
                        logger.debug("on-the-fly impact failed for %s: %s", c.id, exc)
                        impact = None
                magnitude = float((impact or {}).get("magnitude") or 0.0)

                pos = _rival_pos(db, cal, pos_cache)
                pos_factor = 0.5 + (pos if pos is not None else _DEFAULT_POS) / 2.0
                score = round(min(100.0, magnitude * 1.0 * pos_factor), 1)
                days_until = max(0, ((c.window_start or c.event_date) - today).days)

                pos_txt = f"rival PoS {pos:.2f}" if pos is not None else "rival PoS unknown (0.50 assumed)"
                threats.append({
                    "my_asset": ma,
                    "rival_asset": rival,
                    "catalyst": _catalyst_payload(c),
                    "days_until": days_until,
                    "threat_score": score,
                    "rationale": (
                        f"{rival} {c.catalyst_type.replace('_', ' ')} in ~{days_until}d "
                        f"competes with {ma} — impact {magnitude:.0f}, {pos_txt} "
                        f"(factor {pos_factor:.2f})"
                    ),
                })

    threats.sort(key=lambda t: (-t["threat_score"], t["days_until"]))
    return {
        "my_assets": my_assets,
        "threats": threats[:_MAX_THREATS],
        "generated_at": datetime.now(timezone.utc).isoformat(),
    }

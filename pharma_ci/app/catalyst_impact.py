"""Catalyst impact estimation + read-through (slice 3.3 — D05 P037 S001/S021).

Estimates, for any catalyst, **how big it is and who it affects**: a
transparent rule-based **magnitude** (catalyst type × trial phase × date
confidence — every factor auditable, no LLM in the loop), the **affected
assets** (the catalyst asset's live ``competes_with`` neighbors in the
knowledge graph — the read-through set), a **severity tier** for calendar
cues, and a one-line grounded **so-what**. Results are stored on
``catalysts.impact`` (JSONB) by ``recompute_all`` — wired into the landscape
sync tail and ``POST /catalysts/recompute-impact`` — and consumed by the
catalyst calendar payload and the position-watch threat radar
(D06 P042 S001, ``app.api.position_watch``).

Magnitude formula (0–100)::

    magnitude = base(catalyst_type) × phase_mult × confidence_mult

    base:            pdufa 80 · trial_readout 60 ·
                     data_presentation / conference 45 · earnings / other 30
    phase_mult:      0.6 + 0.1 × phase_rank (capped at 1.0), via the
                     catalyst's nct_id → landscape_trials.phase_rank;
                     1.0 when no trial / phase is known (a PDUFA has no NCT —
                     unknown phase must not discount it)
    confidence_mult: 0.8 + 0.2 × confidence (date confidence, clamped 0..1;
                     0.6 — the historic-estimate default — when unset)

Severity: high ≥ 70 · medium ≥ 45 · low otherwise.

All reads are defensive: a missing graph/resolution table yields an empty
read-through set, never an exception that could break the sync.
"""
from __future__ import annotations

import logging
from datetime import date, datetime, timedelta, timezone
from typing import Any

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.models.graph import KgEdge, KgNode
from app.models.intelligence import Catalyst, LandscapeTrial

logger = logging.getLogger(__name__)

# Base magnitude per catalyst type (the rule-first severity prior).
_BASE_MAGNITUDE: dict[str, float] = {
    "pdufa": 80.0,
    "trial_readout": 60.0,
    "data_presentation": 45.0,
    "conference": 45.0,
    "earnings": 30.0,
    "other": 30.0,
}
_DEFAULT_BASE = 30.0          # unknown catalyst types score like "other"
_DEFAULT_CONFIDENCE = 0.6     # the historic-estimate default (catalyst_windows)
_AFFECTED_CAP = 8             # read-through fan-out cap (S001 §10: rank, don't flood)
_INFERRED_WEIGHT = 0.8        # inferred competes_with edges count a little less

_SEVERITY_HIGH = 70.0
_SEVERITY_MEDIUM = 45.0

_PHASE_LABEL = {1: "Phase 1", 2: "Phase 2", 3: "Phase 3", 4: "Phase 4"}

_EVENT_PHRASE = {
    "pdufa": "PDUFA decision",
    "data_presentation": "Data presentation",
    "conference": "Conference presentation",
    "earnings": "Earnings update",
}


# ── graph read-through ────────────────────────────────────────────────────────
def _find_asset_node(db: Session, name: str | None) -> KgNode | None:
    """The asset's graph node — direct key hit, then a read-only canonical hop.

    Asset node keys are the canonical entity name lower-cased (app.trial_graph),
    so a bare lower-cased lookup covers the common case; the resolver fallback
    lets an alias mention ("MGL-3196") still land on its canonical node
    without ever creating entities (this runs from GET paths too).
    """
    low = (name or "").strip().lower()
    if not low:
        return None
    node = db.execute(
        select(KgNode).where(KgNode.node_type == "asset", KgNode.key == low).limit(1)
    ).scalars().first()
    if node is not None:
        return node
    try:
        from app.resolution import _exact_by_norm, follow, normalize

        ent = _exact_by_norm(db, normalize(low), "asset")
        if ent is None:
            return None
        key = ((follow(db, ent).name) or "").strip().lower()
        if not key or key == low:
            return None
        return db.execute(
            select(KgNode).where(KgNode.node_type == "asset", KgNode.key == key).limit(1)
        ).scalars().first()
    except Exception:  # noqa: BLE001 — resolution tables may not be provisioned
        return None


def competing_neighbors(db: Session, asset_name: str | None) -> list[dict[str, Any]]:
    """Live ``competes_with`` neighbors (both directions) of an asset by name.

    Returns ``[{asset, key, weight, inferred, rationale}]`` sorted by weight
    desc then key — weight 1.0 for curated/built edges, 0.8 for inferred ones
    (``meta.inferred``, app.trial_graph). Empty list when the asset has no
    graph node or the graph isn't provisioned; never raises.
    """
    try:
        node = _find_asset_node(db, asset_name)
        if node is None:
            return []
        edges = db.execute(
            select(KgEdge).where(
                KgEdge.rel_type == "competes_with",
                KgEdge.t_invalid.is_(None),
                or_(KgEdge.src_id == node.id, KgEdge.dst_id == node.id),
            )
        ).scalars().all()
        best: dict[Any, dict[str, Any]] = {}
        for e in edges:
            other = e.dst_id if e.src_id == node.id else e.src_id
            if other == node.id:
                continue
            meta = e.meta or {}
            inferred = bool(meta.get("inferred"))
            rec = {
                "weight": _INFERRED_WEIGHT if inferred else 1.0,
                "inferred": inferred,
                "rationale": meta.get("rationale"),
            }
            cur = best.get(other)
            if cur is None or rec["weight"] > cur["weight"]:
                best[other] = rec
        if not best:
            return []
        rows = db.execute(select(KgNode).where(KgNode.id.in_(list(best)))).scalars().all()
        out = [
            {"asset": n.label or n.key, "key": n.key, **best[n.id]}
            for n in rows
        ]
        out.sort(key=lambda r: (-r["weight"], r["key"]))
        return out
    except Exception as exc:  # noqa: BLE001 — graph tables may not exist yet
        logger.debug("competing_neighbors(%r) failed: %s", asset_name, exc)
        return []


# ── magnitude ─────────────────────────────────────────────────────────────────
def _phase_rank_for_nct(db: Session, nct_id: str | None) -> int | None:
    if not (nct_id or "").strip():
        return None
    rank = db.execute(
        select(LandscapeTrial.phase_rank)
        .where(LandscapeTrial.nct_id == nct_id.strip().upper())
        .limit(1)
    ).scalar()
    return rank or None  # 0 = unknown phase, same as no trial


def _severity_tier(magnitude: float) -> str:
    if magnitude >= _SEVERITY_HIGH:
        return "high"
    if magnitude >= _SEVERITY_MEDIUM:
        return "medium"
    return "low"


def _so_what(catalyst: Catalyst, phase_rank: int | None, n_rivals: int) -> str:
    """One-line grounded so-what: what the event is + the read-through breadth."""
    if catalyst.catalyst_type == "trial_readout":
        phrase = f"{_PHASE_LABEL.get(phase_rank or 0, 'Trial')} readout"
    else:
        phrase = _EVENT_PHRASE.get(catalyst.catalyst_type, "Upcoming catalyst")
    subject = (catalyst.asset or "").strip() or (catalyst.company or "").strip() or "unnamed program"
    ind = f" ({catalyst.indication})" if catalyst.indication else ""
    if n_rivals:
        tail = f"read-through to {n_rivals} rival asset{'s' if n_rivals != 1 else ''}"
    else:
        tail = "no mapped rival assets in the graph"
    return f"{phrase} for {subject}{ind} — {tail}"


def compute_impact(
    db: Session,
    catalyst: Catalyst,
    _neighbor_cache: dict[str, list[dict[str, Any]]] | None = None,
) -> dict[str, Any]:
    """Impact assessment for one catalyst (pure read — caller persists).

    Returns ``{magnitude, severity_tier, affected_assets, so_what, computed_at,
    components}`` where ``components`` exposes the rule inputs so the score is
    auditable (the materiality pattern). ``_neighbor_cache`` memoizes the
    graph lookup per asset name across a ``recompute_all`` run.
    """
    base = _BASE_MAGNITUDE.get(catalyst.catalyst_type, _DEFAULT_BASE)
    phase_rank = _phase_rank_for_nct(db, catalyst.nct_id)
    phase_mult = min(1.0, 0.6 + 0.1 * phase_rank) if phase_rank else 1.0
    conf = catalyst.confidence if catalyst.confidence is not None else _DEFAULT_CONFIDENCE
    conf_mult = 0.8 + 0.2 * max(0.0, min(1.0, conf))
    magnitude = round(min(100.0, base * phase_mult * conf_mult), 1)

    asset_key = (catalyst.asset or "").strip().lower()
    if _neighbor_cache is not None and asset_key in _neighbor_cache:
        neighbors = _neighbor_cache[asset_key]
    else:
        neighbors = competing_neighbors(db, catalyst.asset) if asset_key else []
        if _neighbor_cache is not None:
            _neighbor_cache[asset_key] = neighbors
    affected = [
        {"asset": n["asset"], "relation": "competes_with", "weight": n["weight"]}
        for n in neighbors[:_AFFECTED_CAP]
    ]

    return {
        "magnitude": magnitude,
        "severity_tier": _severity_tier(magnitude),
        "affected_assets": affected,
        "so_what": _so_what(catalyst, phase_rank, len(affected)),
        "computed_at": datetime.now(timezone.utc).isoformat(),
        "components": {
            "base": base,
            "phase_rank": phase_rank,
            "phase_multiplier": round(phase_mult, 2),
            "confidence_multiplier": round(conf_mult, 2),
        },
    }


def recompute_all(db: Session, days_ahead: int = 365) -> int:
    """Score every upcoming scheduled catalyst; idempotent overwrite.

    Upcoming = ``status='scheduled'`` with ``event_date`` within ``days_ahead``
    of today. Each row's ``impact`` is recomputed and overwritten (the graph /
    landscape may have changed since the last pass). Commits on success;
    callers guard with try/except + rollback (the sync-tail contract).
    Returns the number of catalysts scored.
    """
    today = date.today()
    rows = db.execute(
        select(Catalyst).where(
            Catalyst.status == "scheduled",
            Catalyst.event_date >= today,
            Catalyst.event_date <= today + timedelta(days=days_ahead),
        )
    ).scalars().all()
    cache: dict[str, list[dict[str, Any]]] = {}
    for c in rows:
        c.impact = compute_impact(db, c, _neighbor_cache=cache)
    db.commit()
    return len(rows)

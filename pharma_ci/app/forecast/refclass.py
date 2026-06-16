"""Reference-class matching (P046-S005) — the tightest historical cohort.

Given an asset's ``{moa_class, indication, phase_rank}``, find the most specific
historically-comparable cohort with an adequate sample size and return its
observed outcome rate + a Wilson 95% interval. The art is specificity vs sample
size: start at the tightest cohort (phase × MoA × indication) and **back off one
dimension at a time** (drop MoA → drop indication → drop phase) until the cohort
has at least ``MIN_N`` members, so the rate is meaningful rather than noise.

The cohort population is ``landscape_trials ∪ historical_trials`` and the outcome
label is the *same* grounded signal the trained model uses (see
``app.forecast.model.build_training_set``): the program **advanced** past its
phase (1) vs the trial was **terminated / withdrawn / suspended** (0). Trials
still sitting at their phase are unresolved and excluded from the base.

Used as the PoS prior / cold-start ([[P045]]) and as a standalone "odds for an
asset like this" lookup; the matched class is surfaced beside every served
forecast so the number is always anchored ([[S002 P045]]).
"""
from __future__ import annotations

import math
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.forecast.model import _TERMINAL  # reuse the model's outcome vocabulary
from app.forecast.priors import map_to_ta_area
from app.models.forecast import HistoricalTrial
from app.models.intelligence import LandscapeTrial

MIN_N = 15           # minimum cohort size before we stop backing off
_Z = 1.96            # 95% Wilson interval

_PHASE_LABEL = {1: "Phase 1", 2: "Phase 2", 3: "Phase 3", 4: "Phase 4"}


def _wilson(k: int, n: int) -> tuple[float, float, float]:
    """Observed rate + Wilson score 95% interval for ``k`` successes in ``n``."""
    if n <= 0:
        return 0.0, 0.0, 0.0
    rate = k / n
    z2 = _Z * _Z
    denom = 1.0 + z2 / n
    center = (rate + z2 / (2 * n)) / denom
    half = (_Z / denom) * math.sqrt(rate * (1 - rate) / n + z2 / (4 * n * n))
    return round(rate, 4), round(max(0.0, center - half), 4), round(min(1.0, center + half), 4)


def _labeled_cohort(db: Session) -> list[dict]:
    """Resolved trials with the advancement/termination label + cohort dimensions.

    Mirrors ``app.forecast.model.build_training_set`` labelling so the reference
    class and the trained model agree on what an outcome is. Indication is
    normalised to a BIO therapy area via ``map_to_ta_area`` so the ``landscape``
    (config keys like ``MASH``) and ``historical`` (already TA areas) populations
    join on a consistent dimension.
    """
    records: dict[str, dict] = {}
    for t in db.execute(
        select(LandscapeTrial).where(LandscapeTrial.phase_rank.isnot(None))
    ).scalars():
        records[t.nct_id] = {
            "asset_norm": t.asset_norm, "phase_rank": t.phase_rank or 0, "status": t.status,
            "indication": t.indication, "moa_class": t.moa_class,
        }
    try:  # the broad historical corpus is optional (table may be empty/absent)
        for h in db.execute(
            select(HistoricalTrial).where(HistoricalTrial.phase_rank.isnot(None))
        ).scalars():
            records.setdefault(h.nct_id, {
                "asset_norm": h.asset_norm, "phase_rank": h.phase_rank or 0, "status": h.status,
                "indication": h.indication, "moa_class": h.moa_class,
            })
    except Exception:  # noqa: BLE001 — historical_trials unavailable → landscape only
        pass

    asset_max: dict[str, int] = {}
    for r in records.values():
        if r["asset_norm"]:
            asset_max[r["asset_norm"]] = max(asset_max.get(r["asset_norm"], 0), r["phase_rank"])

    cohort: list[dict] = []
    for r in records.values():
        if r["phase_rank"] >= 4:
            continue  # Phase 4 = already at the top; "advance" is undefined
        status = (r["status"] or "").upper()
        if status in _TERMINAL:
            outcome = 0
        elif r["asset_norm"] and asset_max.get(r["asset_norm"], 0) > r["phase_rank"]:
            outcome = 1
        else:
            continue  # unresolved — sitting at its phase
        cohort.append({
            "phase_rank": r["phase_rank"],
            "ta_area": map_to_ta_area(r["indication"]),
            "moa_class": (r["moa_class"] or None),
            "outcome": outcome,
        })
    return cohort


def _filter(cohort: list[dict], *, phase_rank, ta_area, moa_class) -> list[dict]:
    out = cohort
    if phase_rank is not None:
        out = [r for r in out if r["phase_rank"] == phase_rank]
    if ta_area is not None:
        out = [r for r in out if r["ta_area"] == ta_area]
    if moa_class is not None:
        out = [r for r in out if r["moa_class"] and r["moa_class"].lower() == moa_class.lower()]
    return out


def _label(level: int, *, phase_rank, moa_class, indication) -> str:
    phase = _PHASE_LABEL.get(phase_rank, "All phases") if phase_rank else "All phases"
    ind = (indication or "").strip() or None
    if level == 0:
        return f"{phase} × {moa_class} × {ind}"
    if level == 1:
        return f"{phase} × {ind} (any MoA)"
    if level == 2:
        return f"{phase} (any MoA, any indication)"
    return "All resolved trials (any phase/MoA/indication)"


def match(db: Session, features: dict) -> dict[str, Any]:
    """Return the tightest adequately-sized reference class for ``features``.

    ``features``: ``{moa_class, indication, phase_rank}``. Backs off
    moa → indication → phase until ``n >= MIN_N``; if no cohort reaches the
    threshold, returns the broadest level computed (with a sparse-cohort note).
    """
    phase_rank = features.get("phase_rank")
    moa_class = features.get("moa_class") or None
    indication = features.get("indication") or None
    ta_area = map_to_ta_area(indication)
    cohort = _labeled_cohort(db)

    # back-off ladder: most specific → broadest (drop MoA, then indication, then phase)
    levels = [
        (0, {"phase_rank": phase_rank, "ta_area": ta_area, "moa_class": moa_class}),
        (1, {"phase_rank": phase_rank, "ta_area": ta_area, "moa_class": None}),
        (2, {"phase_rank": phase_rank, "ta_area": None, "moa_class": None}),
        (3, {"phase_rank": None, "ta_area": None, "moa_class": None}),
    ]
    # if the asset has no MoA, level 0 == level 1 — skip the redundant rung
    if not moa_class:
        levels = [lv for lv in levels if lv[0] != 0]
    # if the asset has no indication, the indication rungs collapse to phase-only
    if not ta_area:
        levels = [lv for lv in levels if lv[0] not in (0, 1)]

    chosen = None
    for level, filt in levels:
        members = _filter(cohort, **filt)
        if len(members) >= MIN_N:
            chosen = (level, filt, members)
            break
    if chosen is None:
        # nothing hit the threshold — fall back to the broadest rung we computed
        level, filt = levels[-1]
        chosen = (level, filt, _filter(cohort, **filt))

    level, _filt, members = chosen
    n = len(members)
    advanced = sum(r["outcome"] for r in members)
    rate, ci_low, ci_high = _wilson(advanced, n)
    return {
        "label": _label(level, phase_rank=phase_rank, moa_class=moa_class, indication=indication),
        "n": n,
        "advanced": advanced,
        "rate": rate if n else None,
        "ci_low": ci_low if n else None,
        "ci_high": ci_high if n else None,
        "backoff_level": level,
        "ta_area": ta_area,
        "min_n": MIN_N,
        "sparse": n < MIN_N,
        "outcome_definition": (
            "advanced past phase (1) vs terminated/withdrawn/suspended (0), over "
            "landscape_trials ∪ historical_trials; Wilson 95% interval."
        ),
    }

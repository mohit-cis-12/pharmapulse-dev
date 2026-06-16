"""Forecast ledger + calibration loop (P4) — the credibility engine.

A forecaster you can trust is one that *grades itself in the open*. This module:

* ``persist_prediction`` — log every grounded forward forecast to the ledger.
* ``resolve_pending``    — when the real outcome lands (a tracked trial advances a
  phase or is terminated), mark the prediction resolved and score its Brier.
* ``backtest``           — bootstrap a meaningful reliability curve *now* by
  scoring the base-rate model against trials whose status is already resolved
  (COMPLETED = 1 vs TERMINATED/WITHDRAWN/SUSPENDED = 0). Outcome is the
  status-derivable "did the program reach completion or fail out"; CT.gov status
  does not capture endpoint success — a stated limitation, surfaced in the UI.
* ``scorecard``          — aggregate Brier, the Brier Skill Score vs a naive
  base-rate baseline, a reliability diagram (predicted-bin → observed rate), and
  counts. Honest about small n.

Brier score = mean((p − outcome)²); lower is better. Skill = 1 − brier/baseline.
"""
from __future__ import annotations

import logging
from datetime import date, datetime, timedelta, timezone

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.forecast.priors import reference_class
from app.models.forecast import Prediction
from app.models.intelligence import Catalyst, LandscapeTrial, TrialStatusHistory

logger = logging.getLogger(__name__)

_TERMINAL = {"TERMINATED", "WITHDRAWN", "SUSPENDED"}
_COMPLETED = {"COMPLETED"}


# ── persisting forward forecasts ─────────────────────────────────────────────────
def _nearest_catalyst_date(db: Session, asset: str | None) -> date | None:
    if not asset:
        return None
    today = datetime.now(timezone.utc).date()
    cats = db.execute(select(Catalyst).where(Catalyst.asset.isnot(None))).scalars().all()
    al = asset.lower()
    upcoming = sorted(
        [c.event_date for c in cats if c.asset and al in c.asset.lower()
         and c.event_date and c.event_date >= today]
    )
    return upcoming[0] if upcoming else None


def persist_prediction(db: Session, forecast: dict, created_by=None) -> Prediction | None:
    """Log a grounded forward forecast to the ledger (deduped per subject per day)."""
    if not forecast or forecast.get("insufficient_signal") or forecast.get("probability") is None:
        return None
    subj = forecast.get("subject") or {}
    sv = subj.get("asset") or subj.get("value") or ""
    if not sv:
        return None
    key = f"live:{sv.lower()}:{date.today().isoformat()}"
    existing = db.execute(select(Prediction).where(Prediction.dedup_key == key)).scalars().first()
    br = forecast.get("base_rate") or {}
    resolves_on = _nearest_catalyst_date(db, sv) or (date.today() + timedelta(days=365))
    fields = dict(
        kind="live", subject_type=subj.get("type"), subject_value=sv, asset=subj.get("asset"),
        indication=subj.get("indication"), phase_rank=subj.get("phase_rank"),
        moa_class=subj.get("moa_class"), nct_id=subj.get("nct_id"),
        question=forecast.get("question"), horizon=forecast.get("horizon"),
        probability=forecast.get("probability"), llm_probability=forecast.get("llm_probability"),
        base_rate=(br.get("p") if isinstance(br, dict) else None),
        confidence=forecast.get("confidence"), rationale=forecast.get("rationale"),
        payload={"drivers": forecast.get("drivers"), "so_what": forecast.get("so_what"),
                 "leading_indicators": forecast.get("leading_indicators")},
        model=forecast.get("model"), created_by=created_by, resolves_on=resolves_on,
    )
    if existing:
        for k, v in fields.items():
            setattr(existing, k, v)
        # a re-issued forecast supersedes the prior one → it's unresolved again
        existing.resolution_status = "pending"
        existing.outcome = None
        existing.brier = None
        existing.outcome_label = None
        existing.resolved_at = None
        db.commit()
        return existing
    row = Prediction(dedup_key=key, resolution_status="pending", **fields)
    db.add(row)
    db.commit()
    return row


# ── resolution ───────────────────────────────────────────────────────────────────
def _score(row: Prediction, outcome: int, label: str) -> None:
    row.outcome = outcome
    row.outcome_label = label
    p = row.probability if row.probability is not None else (row.base_rate or 0.5)
    row.brier = round((p - outcome) ** 2, 4)
    row.resolution_status = "resolved"
    row.resolved_at = datetime.now(timezone.utc)


def resolve_pending(db: Session) -> dict:
    """Resolve live predictions whose asset has since terminated or advanced."""
    pend = db.execute(
        select(Prediction).where(Prediction.resolution_status == "pending",
                                 Prediction.kind == "live")
    ).scalars().all()
    resolved = 0
    for row in pend:
        if not row.asset:
            continue
        al = row.asset.lower()
        trials = db.execute(
            select(LandscapeTrial).where(LandscapeTrial.asset_norm.isnot(None))
        ).scalars().all()
        mine = [t for t in trials if t.asset_norm and al in t.asset_norm.lower()]
        if not mine:
            continue
        # negative: any tracked trial terminated; positive: max phase advanced past prediction
        if any((t.status or "").upper() in _TERMINAL for t in mine):
            _score(row, 0, "a tracked trial was terminated/withdrawn")
            resolved += 1
        else:
            max_now = max((t.phase_rank or 0) for t in mine)
            if row.phase_rank and max_now > row.phase_rank:
                _score(row, 1, f"advanced to phase rank {max_now}")
                resolved += 1
    db.commit()
    return {"checked": len(pend), "resolved": resolved}


# ── backtest (bootstrap the reliability curve from resolved trials) ────────────────
def backtest(db: Session, limit: int = 500) -> dict:
    """Score the base-rate model against ADVANCEMENT — the event it predicts.

    Outcome is matched to the predictor (P(advance from this phase)):
      * 1 = the asset reached a HIGHER phase than this trial (the program advanced),
      * 0 = this trial was terminated / withdrawn / suspended (it failed out).
    Trials still at their phase (recruiting/active/completed-but-not-advanced) are
    unresolved and skipped. This keeps prediction and outcome about the same event,
    so the Brier/skill is meaningful (vs the earlier completion≠success mismatch).
    """
    trials = db.execute(
        select(LandscapeTrial).where(LandscapeTrial.phase_rank.isnot(None))
    ).scalars().all()
    # per-asset max phase reached (the advancement signal)
    asset_max: dict[str, int] = {}
    for t in trials:
        if t.asset_norm:
            asset_max[t.asset_norm] = max(asset_max.get(t.asset_norm, 0), t.phase_rank or 0)

    made = 0
    for t in trials:
        if (t.phase_rank or 0) >= 4:
            continue  # Phase 4 = already at the top; "advance" is undefined
        status = (t.status or "").upper()
        if status in _TERMINAL:
            outcome = 0
        elif t.asset_norm and asset_max.get(t.asset_norm, 0) > (t.phase_rank or 0):
            outcome = 1  # the asset advanced beyond this trial's phase
        else:
            continue  # unresolved
        key = f"backtest:{t.nct_id}"
        if db.execute(select(Prediction.id).where(Prediction.dedup_key == key)).first():
            continue
        ref = reference_class(db, phase_rank=t.phase_rank, indication=t.indication, moa=t.moa_class)
        p = ref["next_transition"]["p"] or ref["loa_from_phase"]["p"]
        row = Prediction(
            kind="backtest", subject_type="trial", subject_value=t.asset or t.nct_id,
            asset=t.asset, indication=t.indication, phase_rank=t.phase_rank,
            moa_class=t.moa_class, nct_id=t.nct_id,
            question=f"Would {t.asset or t.nct_id} ({t.nct_id}) advance from {t.phase}?",
            horizon="advancement past current phase", probability=round(p, 4), base_rate=round(p, 4),
            model="base-rate", resolution_status="resolved", outcome=outcome,
            outcome_label="advanced to a later phase" if outcome else f"status {status.lower()}",
            brier=round((p - outcome) ** 2, 4), resolved_at=datetime.now(timezone.utc),
            dedup_key=key,
        )
        db.add(row)
        made += 1
        if made >= limit:
            break
    db.commit()
    return {"created": made}


# ── scorecard ──────────────────────────────────────────────────────────────────────
def track_record_summary(db: Session) -> dict | None:
    """Compact calibration chip for the serving payload (P051 → S002 serving).

    ``{brier, n_resolved, last_resolved_at, calibration_gap}`` over every
    resolved ledger row — or ``None`` until anything has resolved, so the UI can
    honestly show no chip rather than a fake one. ``calibration_gap`` (observed
    − mean predicted) also feeds the serving band's systematic-bias term.
    """
    rows = db.execute(
        select(Prediction.probability, Prediction.outcome, Prediction.resolved_at)
        .where(Prediction.resolution_status == "resolved",
               Prediction.outcome.isnot(None),
               Prediction.probability.isnot(None))
    ).all()
    if not rows:
        return None
    n = len(rows)
    brier = sum((p - o) ** 2 for p, o, _ in rows) / n
    mean_pred = sum(p for p, _, _ in rows) / n
    observed = sum(o for _, o, _ in rows) / n
    last = max((r for _, _, r in rows if r is not None), default=None)
    return {
        "brier": round(brier, 4),
        "n_resolved": n,
        "last_resolved_at": last.isoformat() if last else None,
        "calibration_gap": round(observed - mean_pred, 4),
    }


def scorecard(db: Session) -> dict:
    rows = db.execute(
        select(Prediction).where(Prediction.resolution_status == "resolved",
                                 Prediction.outcome.isnot(None),
                                 Prediction.probability.isnot(None))
    ).scalars().all()
    total = db.execute(select(func.count()).select_from(Prediction)).scalar() or 0
    pending = db.execute(
        select(func.count()).select_from(Prediction).where(Prediction.resolution_status == "pending")
    ).scalar() or 0

    n = len(rows)
    if n == 0:
        return {"resolved": 0, "pending": pending, "total": total, "brier": None,
                "baseline_brier": None, "skill": None, "base_outcome_rate": None,
                "reliability": [], "note": "No resolved predictions yet — run a backtest or wait for live outcomes."}

    outcomes = [r.outcome for r in rows]
    base_rate_obs = sum(outcomes) / n
    brier = sum((r.probability - r.outcome) ** 2 for r in rows) / n
    baseline = sum((base_rate_obs - o) ** 2 for o in outcomes) / n
    skill = (1 - brier / baseline) if baseline > 0 else None

    # reliability diagram — 5 bins of predicted probability
    bins = [(0, 0.2), (0.2, 0.4), (0.4, 0.6), (0.6, 0.8), (0.8, 1.01)]
    reliability = []
    for lo, hi in bins:
        b = [r for r in rows if lo <= r.probability < hi]
        if b:
            reliability.append({
                "bin": f"{int(lo * 100)}–{int(min(hi, 1) * 100)}%",
                "n": len(b),
                "mean_predicted": round(sum(r.probability for r in b) / len(b), 3),
                "observed_rate": round(sum(r.outcome for r in b) / len(b), 3),
            })

    # Calibration gap (observed − predicted), mean abs and signed — a neutral,
    # honest descriptor of how far the prior sits from reality on this set.
    mean_pred = sum(r.probability for r in rows) / n
    calib_gap = round(base_rate_obs - mean_pred, 3)        # signed: + = prior under-predicts
    calib_error = round(sum(abs(r.probability - r.outcome) for r in rows) / n, 3)

    return {
        "resolved": n, "pending": pending, "total": total,
        "brier": round(brier, 4),
        "baseline_brier": round(baseline, 4),
        "skill": round(skill, 4) if skill is not None else None,
        "calibration_gap": calib_gap,
        "calibration_error": calib_error,
        "mean_predicted": round(mean_pred, 3),
        "base_outcome_rate": round(base_rate_obs, 3),
        "reliability": reliability,
        "outcome_definition": ("Backtest outcome = the program ADVANCED past this phase (1) "
                               "vs the trial was TERMINATED/WITHDRAWN/SUSPENDED (0), matched to "
                               "the predicted advance probability. Endpoint success isn't captured "
                               "by CT.gov status — a known limitation; live approval outcomes "
                               "accrue over time."),
    }

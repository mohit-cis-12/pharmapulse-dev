"""Automated outcome resolution (P051-S001) — the forecast ledger grades itself.

``resolve_outcomes`` labels the outcome for ``Prediction`` rows that lack one by
joining the trial status record strictly AFTER each prediction's date:

* a ``trial_status_history`` snapshot — or the live ``landscape_trials`` row,
  when its update stamp postdates the prediction — showing **TERMINATED /
  WITHDRAWN / SUSPENDED** → outcome **0** (the program failed out);
* the subject reaching a ``phase_rank`` ABOVE the prediction's → outcome **1**
  (the program **advanced**) — the same advancement-vs-terminated vocabulary the
  trained model (``app.forecast.model``) and the reference class (``refclass``)
  use, so the Brier the ledger accumulates scores exactly the event the model
  predicts.

Evidence from before the prediction date never resolves a row (a prediction
must not be graded against facts already known when it was made), and rows with
no post-prediction terminal/advancement evidence stay pending — censored, not
guessed. Runs weekly from beat (``resolve_forecast_outcomes``) and on demand
via ``POST /forecast/resolve-outcomes`` (admin).
"""
from __future__ import annotations

import logging

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.forecast.model import _TERMINAL  # one outcome vocabulary, everywhere
from app.forecast.track_record import _score
from app.models.forecast import Prediction
from app.models.intelligence import LandscapeTrial, TrialStatusHistory

logger = logging.getLogger(__name__)


def _live_stamp(t: LandscapeTrial):
    """When the live row's current values were last touched (tz-aware)."""
    return t.updated_at or t.last_synced_at or t.created_at


def _relevant_trials(row: Prediction, trials: list[LandscapeTrial],
                     by_nct: dict[str, LandscapeTrial]) -> list[LandscapeTrial]:
    """The tracked trials a prediction is about — by NCT, else by asset match."""
    if row.nct_id and row.nct_id in by_nct:
        return [by_nct[row.nct_id]]
    if row.asset:
        al = row.asset.lower()
        return [t for t in trials if t.asset_norm and al in t.asset_norm.lower()]
    return []


def _outcome_after(db: Session, row: Prediction,
                   mine: list[LandscapeTrial]) -> tuple[int | None, str | None]:
    """The (outcome, label) the post-prediction record supports — or (None, None)."""
    cutoff = row.created_at
    hist = db.execute(
        select(TrialStatusHistory)
        .where(TrialStatusHistory.nct_id.in_([t.nct_id for t in mine]),
               TrialStatusHistory.recorded_at > cutoff)
        .order_by(TrialStatusHistory.recorded_at.asc())
    ).scalars().all()

    # negative: a trial flipped terminal after the prediction was made
    term = next((h for h in hist if (h.status or "").upper() in _TERMINAL), None)
    if term is None:
        term = next(
            (t for t in mine if (t.status or "").upper() in _TERMINAL
             and _live_stamp(t) is not None and _live_stamp(t) > cutoff),
            None,
        )
    if term is not None:
        return 0, f"{term.nct_id} {(term.status or '').lower()} after the prediction"

    # positive: the subject reached a phase above the prediction's
    if row.phase_rank:
        adv = next((h for h in hist if (h.phase_rank or 0) > row.phase_rank), None)
        if adv is None:
            adv = next(
                (t for t in mine if (t.phase_rank or 0) > row.phase_rank
                 and _live_stamp(t) is not None and _live_stamp(t) > cutoff),
                None,
            )
        if adv is not None:
            return 1, f"advanced to phase rank {adv.phase_rank} after the prediction"
    return None, None  # ambiguous — stays pending (censored, not guessed)


def resolve_outcomes(db: Session) -> dict:
    """Label outcomes for ledger rows lacking one; persist; return {resolved, brier}.

    ``brier`` is the mean Brier of the rows resolved in THIS pass (None when
    nothing resolved) — the overall track record lives in ``scorecard`` /
    ``track_record_summary``.
    """
    pend = db.execute(
        select(Prediction).where(Prediction.resolution_status == "pending",
                                 Prediction.outcome.is_(None))
    ).scalars().all()
    if not pend:
        return {"checked": 0, "resolved": 0, "brier": None}

    trials = db.execute(select(LandscapeTrial)).scalars().all()
    by_nct = {t.nct_id: t for t in trials}

    newly: list[Prediction] = []
    for row in pend:
        mine = _relevant_trials(row, trials, by_nct)
        if not mine:
            continue
        outcome, label = _outcome_after(db, row, mine)
        if outcome is None:
            continue
        _score(row, outcome, label)
        newly.append(row)
    db.commit()

    briers = [r.brier for r in newly if r.brier is not None]
    result = {
        "checked": len(pend),
        "resolved": len(newly),
        "brier": round(sum(briers) / len(briers), 4) if briers else None,
    }
    logger.info("resolve_outcomes: %s", result)
    return result

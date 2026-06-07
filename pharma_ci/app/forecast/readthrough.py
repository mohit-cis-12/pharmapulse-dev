"""Class read-through (T1, SPOT-style) — condition an asset's prior on its class.

When other assets in the same mechanism class have *realized* outcomes, that's
evidence about a sibling still in flight. We compute a **class-conditioned base
rate**: among same-MoA(+indication) siblings, the share that advanced vs failed.
A strong class track record reads through as a positive prior adjustment (and a
cited driver); a class littered with terminations reads through negatively.

This is the practical, grounded form of "SPOT-style" sequential outcome modeling:
a class-conditioned prior + the sequential Bayesian update the engine already does
on new signals — not the literal SPOT meta-learner (which needs richer per-trial
inputs we don't carry). Built from the landscape spine; honest "insufficient
signal" when the class is too small.
"""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.intelligence import LandscapeTrial

_TERMINAL = {"TERMINATED", "WITHDRAWN", "SUSPENDED"}


def class_readthrough(db: Session, subject: dict) -> dict | None:
    """Class-conditioned outcome read-through for the subject's MoA class.

    Returns ``None`` when the subject has no usable MoA, or a dict:
    ``{moa_class, indication, siblings, advanced, terminated, class_success_rate,
       direction, note}`` — ``class_success_rate`` is None when the resolved
    sibling count is too small to mean anything.
    """
    moa = subject.get("moa_class")
    if not moa or moa == "Other":
        return None
    indication = subject.get("indication")
    self_asset = (subject.get("asset") or "").lower().strip()

    conds = [LandscapeTrial.moa_class == moa]
    if indication:
        conds.append(LandscapeTrial.indication == indication)
    trials = db.execute(select(LandscapeTrial).where(*conds)).scalars().all()

    # group siblings by asset (exclude the subject itself); take each asset's max phase + worst-case terminal
    by_asset: dict[str, dict] = {}
    for t in trials:
        an = (t.asset_norm or "").lower().strip()
        if not an or an == self_asset or self_asset in an or an in self_asset:
            continue
        g = by_asset.setdefault(an, {"asset": t.asset or an, "max_phase": 0, "terminal": False})
        g["max_phase"] = max(g["max_phase"], t.phase_rank or 0)
        if (t.status or "").upper() in _TERMINAL:
            g["terminal"] = True

    # a sibling "advanced" if it reached phase >= 3 (late-stage validation) and isn't terminal;
    # "terminated" if it has a terminal status. (Resolved = advanced or terminated.)
    advanced = [g["asset"] for g in by_asset.values() if g["max_phase"] >= 3 and not g["terminal"]]
    terminated = [g["asset"] for g in by_asset.values() if g["terminal"]]
    resolved = len(advanced) + len(terminated)

    if resolved < 2:
        return {
            "moa_class": moa, "indication": indication,
            "siblings": [g["asset"] for g in by_asset.values()][:10],
            "advanced": advanced, "terminated": terminated,
            "class_success_rate": None, "direction": "none",
            "note": f"Insufficient signal — only {resolved} resolved {moa} sibling(s) to read through.",
        }

    rate = round(len(advanced) / resolved, 3)
    direction = "+" if rate >= 0.6 else "-" if rate <= 0.34 else "neutral"
    note = (f"{len(advanced)}/{resolved} resolved {moa} assets"
            + (f" in {indication}" if indication else "")
            + f" advanced to late stage ({rate:.0%}) — class reads through "
            + {"+": "positively", "-": "negatively", "neutral": "neutrally"}[direction] + ".")
    return {
        "moa_class": moa, "indication": indication,
        "siblings": [g["asset"] for g in by_asset.values()][:10],
        "advanced": advanced, "terminated": terminated,
        "class_success_rate": rate, "direction": direction, "note": note,
    }

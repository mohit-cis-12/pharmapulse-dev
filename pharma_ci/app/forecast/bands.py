"""Honest confidence bands (T1) — an interval whose width reflects *real* uncertainty.

A bare point probability over-claims. We attach a band built from three grounded
uncertainty sources, combined in quadrature (treated as independent):

1. **Reference-class sampling uncertainty** — a Wilson score interval on the
   effective sample size ``n_eff`` backing the base rate. Thin data ⇒ wide band.
2. **Ensemble disagreement** — the spread (stdev) across the base-rate, trained-
   model and LLM probabilities. When they disagree, we're less sure.
3. **Calibration error** — how far the live track record sits from the diagonal
   (the measured calibration gap), scaled down as a systematic-bias term.

The band is honest, not cosmetic: with little data and disagreeing signals it will
(correctly) be wide. ``drivers`` names the dominant source so the UI can explain it.
"""
from __future__ import annotations

import math

_Z = 1.96  # 95%


def _wilson_halfwidth(p: float, n: int) -> float:
    """Half-width of the Wilson score interval for a proportion p over n obs."""
    if n <= 0:
        return 0.45  # no reference data → near-maximal uncertainty
    z = _Z
    denom = 1.0 + z * z / n
    hw = (z / denom) * math.sqrt(p * (1.0 - p) / n + z * z / (4.0 * n * n))
    return hw


def confidence_band(
    p: float,
    *,
    base_p: float | None = None,
    model_p: float | None = None,
    llm_p: float | None = None,
    n_eff: int | None = None,
    calib_gap: float | None = None,
) -> dict:
    """Return ``{lo, hi, width, half_width, drivers}`` around the calibrated p."""
    n_eff = int(n_eff or 0)
    members = [x for x in (base_p, model_p, llm_p) if x is not None]

    wilson = _wilson_halfwidth(p, n_eff)
    if len(members) >= 2:
        mean = sum(members) / len(members)
        ensemble_sd = math.sqrt(sum((x - mean) ** 2 for x in members) / len(members))
    else:
        ensemble_sd = 0.0
    calib_term = 0.5 * abs(calib_gap) if calib_gap is not None else 0.0

    half = math.sqrt(wilson ** 2 + ensemble_sd ** 2 + calib_term ** 2)
    half = max(0.02, min(half, 0.45))  # keep sane; never absurdly tight or [0,1]
    lo = max(0.0, round(p - half, 4))
    hi = min(1.0, round(p + half, 4))

    # explain the dominant source(s)
    drivers: list[str] = []
    if n_eff < 20:
        drivers.append(f"thin reference class (n={n_eff})")
    if ensemble_sd >= 0.12:
        drivers.append("the base rate, model and LLM disagree")
    if calib_term >= 0.08:
        drivers.append("the live track record is miscalibrated")
    if not drivers:
        drivers.append("well-supported — narrow band")

    return {
        "lo": lo, "hi": hi, "width": round(hi - lo, 4), "half_width": round(half, 4),
        "n_eff": n_eff, "ensemble_sd": round(ensemble_sd, 4),
        "drivers": drivers,
    }

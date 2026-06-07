"""Forecast package — base-rate priors (P1) and, later, the prediction engine.

``priors`` holds the transparent reference class: literature phase-transition
probabilities + therapy-area multipliers + the biomarker uplift, plus an
"observed in our coverage" overlay computed live from the platform's own trials.
"""
from app.forecast.priors import reference_class, seed_priors

__all__ = ["reference_class", "seed_priors"]

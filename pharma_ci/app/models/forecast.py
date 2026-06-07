"""Forecast models — the base-rate priors that anchor the foresight engine.

``forecast_priors`` holds the *transparent, citable reference class*: published
clinical-development success rates (phase-transition probabilities, therapy-area
multipliers, the biomarker uplift) seeded from BIO/Biomedtracker + Wong et al.
Storing them as rows (not hardcoded) makes them inspectable, tunable, and lets
the P4 calibration loop UPDATE them from resolved outcomes (``source`` flips
``literature`` → ``calibrated``). Probabilities/multipliers live in ``p``;
``kind`` discriminates how a row is used.
"""
from __future__ import annotations

import uuid

from sqlalchemy import Column, Date, DateTime, Float, Integer, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.sql import func

from app.database import Base


class ForecastPrior(Base):
    """One base-rate fact in the reference class (a probability or a multiplier)."""

    __tablename__ = "forecast_priors"
    __table_args__ = (UniqueConstraint("prior_key", name="uq_forecast_priors_key"),)

    id = Column(PGUUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    # Stable identity for upsert: "transition:1", "ta_mult:ONCOLOGY", "modifier:biomarker".
    prior_key = Column(String(128), nullable=False)
    # transition | ta_multiplier | modifier   (extensible string, no DB enum)
    kind = Column(String(32), nullable=False, index=True)
    label = Column(String(256), nullable=False)
    p = Column(Float, nullable=False)            # probability (transition) or multiplier
    phase_rank = Column(Integer, nullable=True)  # 1..4 for transitions
    scope = Column(String(64), nullable=True)    # TA area for multipliers; else null
    n = Column(Integer, nullable=True)           # sample size (null for literature)
    source = Column(String(24), nullable=False, default="literature")  # literature|observed|calibrated
    citation = Column(Text, nullable=True)
    meta = Column(JSONB, nullable=True)
    updated_at = Column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=True
    )
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    def __repr__(self) -> str:  # pragma: no cover
        return f"<ForecastPrior {self.prior_key} p={self.p} {self.source}>"


class Prediction(Base):
    """The forecast ledger — every prediction stored so it can be scored.

    This is the credibility engine: each row keeps the calibrated probability and,
    once the real outcome lands (auto-resolution or a grounded backtest), the
    realized ``outcome`` (1/0) and its ``brier`` = (probability − outcome)². The
    Track-Record dashboard aggregates these into a Brier score + reliability
    diagram. ``kind`` separates forward ``live`` predictions from retrospective
    ``backtest`` rows used to calibrate the base-rate model on resolved trials.
    """

    __tablename__ = "predictions"
    __table_args__ = (UniqueConstraint("dedup_key", name="uq_predictions_dedup_key"),)

    id = Column(PGUUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    kind = Column(String(16), nullable=False, default="live")  # live | backtest
    subject_type = Column(String(24), nullable=True)
    subject_value = Column(String(512), nullable=True, index=True)
    asset = Column(String(512), nullable=True)
    indication = Column(String(32), nullable=True, index=True)
    phase_rank = Column(Integer, nullable=True)
    moa_class = Column(String(128), nullable=True)
    nct_id = Column(String(32), nullable=True, index=True)

    question = Column(Text, nullable=True)
    horizon = Column(String(200), nullable=True)
    probability = Column(Float, nullable=True)       # the calibrated headline
    llm_probability = Column(Float, nullable=True)
    base_rate = Column(Float, nullable=True)
    confidence = Column(String(16), nullable=True)
    rationale = Column(Text, nullable=True)
    payload = Column(JSONB, nullable=True)           # full forecast (audit)

    model = Column(String(64), nullable=True)
    created_by = Column(PGUUID(as_uuid=True), nullable=True)

    resolves_on = Column(Date, nullable=True)
    resolution_status = Column(String(16), nullable=False, default="pending", index=True)  # pending|resolved
    outcome = Column(Integer, nullable=True)         # 1 = event happened, 0 = not
    outcome_label = Column(String(256), nullable=True)
    brier = Column(Float, nullable=True)
    resolved_at = Column(DateTime(timezone=True), nullable=True)

    dedup_key = Column(String(512), nullable=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False, index=True)

    def __repr__(self) -> str:  # pragma: no cover
        return f"<Prediction {self.subject_value!r} p={self.probability} {self.resolution_status}>"


class HistoricalTrial(Base):
    """A broad, representative CT.gov trial pulled for training + calibration (AACT-style).

    The outcome model's bottleneck was data volume + selection bias (only the
    ~hundreds of tracked competitive trials). This table holds a large, broad
    sample of interventional drug trials across many conditions — the same data
    AACT aggregates — sourced free from the CT.gov v2 API (no account). It feeds
    ``build_training_set`` (unioned with the tracked landscape) so the model learns
    on a representative population and the calibration gap shrinks.
    """

    __tablename__ = "historical_trials"

    id = Column(PGUUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    nct_id = Column(String(32), nullable=False, unique=True, index=True)
    asset = Column(String(512), nullable=True)
    asset_norm = Column(String(512), nullable=True, index=True)
    phase_rank = Column(Integer, nullable=True, index=True)
    status = Column(String(48), nullable=True, index=True)
    condition = Column(String(512), nullable=True)
    indication = Column(String(64), nullable=True)   # mapped BIO area, if resolvable
    moa_class = Column(String(128), nullable=True)
    sponsor_raw = Column(String(512), nullable=True)
    enrollment = Column(Integer, nullable=True)
    source = Column(String(24), nullable=False, default="ctgov_v2")
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    def __repr__(self) -> str:  # pragma: no cover
        return f"<HistoricalTrial {self.nct_id} {self.asset_norm!r} p{self.phase_rank} {self.status}>"

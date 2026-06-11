"""Tier-2 intelligence models (Plan.txt v2.0 addendum).

Three tables that lift the product from a news monitor to an intelligence system:

* ``landscape_trials`` — one row per tracked ClinicalTrials.gov study, the
  structured spine of the competitive **landscape model** (asset × phase × MoA).
* ``catalysts``        — dated, forward-looking events for the **catalyst
  calendar** (trial readouts from CT.gov completion dates + LLM-extracted
  corpus catalysts: PDUFA dates, conference presentations, guided data drops).
* ``signals``          — detected *changes* for the **"what changed" engine**
  (new entrants, volume spikes, high-impact events, trial-status flips).

All three are plain queryable tables; ``source`` / ``type`` columns are strings
(not DB enums) so new kinds can be added without a migration. Each carries a
``dedup_key`` so periodic re-sync/re-detection is idempotent.
"""
from __future__ import annotations

import uuid

from sqlalchemy import (
    Column,
    Date,
    DateTime,
    Float,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.sql import func

from app.database import Base


class LandscapeTrial(Base):
    """A ClinicalTrials.gov study, parsed into the landscape model's spine."""

    __tablename__ = "landscape_trials"

    id = Column(PGUUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    nct_id = Column(String(32), nullable=False, unique=True, index=True)
    indication = Column(String(32), nullable=True, index=True)  # MASH / AUD / ALD
    # The lead intervention name — the "asset" the landscape is keyed on.
    asset = Column(String(512), nullable=True, index=True)
    asset_norm = Column(String(512), nullable=True, index=True)
    moa_class = Column(String(128), nullable=True, index=True)
    sponsor_raw = Column(String(512), nullable=True)
    sponsor_norm = Column(String(512), nullable=True, index=True)
    phase = Column(String(32), nullable=True)  # e.g. "PHASE3" or "PHASE1/PHASE2"
    phase_rank = Column(Integer, nullable=True, index=True)  # 1..4 (combos = max)
    status = Column(String(48), nullable=True, index=True)
    title = Column(Text, nullable=True)
    start_date = Column(Date, nullable=True)
    primary_completion_date = Column(Date, nullable=True, index=True)
    completion_date = Column(Date, nullable=True)
    enrollment = Column(Integer, nullable=True)
    locations_count = Column(Integer, nullable=True)
    url = Column(String(512), nullable=True)
    last_synced_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=True
    )

    def __repr__(self) -> str:  # pragma: no cover
        return f"<LandscapeTrial {self.nct_id} {self.asset!r} {self.phase}>"


class TrialStatusHistory(Base):
    """Append-on-change snapshot of a trial's status (Plan.txt A10).

    The landscape sync writes a row only when a study is first seen or its
    status / phase changes, so the rows form a true status timeline and a
    recruiting→completed/terminated flip is detectable (vs the live
    ``landscape_trials`` row which only holds the latest value).
    """

    __tablename__ = "trial_status_history"

    id = Column(PGUUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    nct_id = Column(String(32), nullable=False, index=True)
    asset = Column(String(512), nullable=True)
    indication = Column(String(32), nullable=True)
    status = Column(String(48), nullable=True)
    phase_rank = Column(Integer, nullable=True)
    recorded_at = Column(
        DateTime(timezone=True), server_default=func.now(), nullable=False, index=True
    )

    def __repr__(self) -> str:  # pragma: no cover
        return f"<TrialStatusHistory {self.nct_id} {self.status} @{self.recorded_at}>"


class TrialInvestigator(Base):
    """A trial's overall official / principal investigator (Plan.txt F87).

    Captured from ClinicalTrials.gov ``overallOfficials`` during the landscape
    sync, so KOLs can be ranked by trial involvement per indication.
    """

    __tablename__ = "trial_investigators"

    id = Column(PGUUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    nct_id = Column(String(32), nullable=False, index=True)
    name = Column(String(512), nullable=False)
    name_norm = Column(String(512), nullable=False, index=True)
    affiliation = Column(String(512), nullable=True)
    role = Column(String(64), nullable=True)
    indication = Column(String(32), nullable=True, index=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    def __repr__(self) -> str:  # pragma: no cover
        return f"<TrialInvestigator {self.name!r} {self.nct_id}>"


class InvestigatorProfile(Base):
    """Materialized per-person KOL projection (slice 3.4 — P020-S001/P074-S001).

    One row per distinct investigator ``name_norm``, rebuilt from
    ``trial_investigators`` (+ a ``landscape_trials`` join for phase /
    indication / sponsor / start) by
    ``app.investigator_profiles.refresh_investigator_profiles`` — the screening
    engine runs over single tables, so people need this aggregate to be
    screenable. CT.gov-PI-only by product decision (no publications gate).

    ``indications`` is a Postgres ARRAY (not JSONB) so the screener compiles
    membership filters to ``= ANY(...)`` / ``&&`` overlap without JSON
    operators; ``sponsors`` stays JSONB (display-only, never filtered).
    ``centrality`` is degree centrality over the shared-trial co-investigator
    graph (P074-S001 MVP): distinct co-investigators / (N - 1), 0..1.
    """

    __tablename__ = "investigator_profiles"

    id = Column(PGUUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    name_norm = Column(String(255), nullable=False, unique=True, index=True)
    display_name = Column(String(512), nullable=False)
    affiliation = Column(String(512), nullable=True)  # most frequent affiliation
    trial_count = Column(Integer, nullable=False, default=0, index=True)
    max_phase_rank = Column(Integer, nullable=True, index=True)  # 1..4
    indications = Column(ARRAY(String(32)), nullable=True)  # distinct, e.g. ["MASH"]
    sponsors = Column(JSONB, nullable=True)  # distinct sponsor_norm, capped at 10
    last_trial_start = Column(Date, nullable=True, index=True)
    centrality = Column(Float, nullable=True, index=True)  # degree centrality, 0..1
    updated_at = Column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=True
    )

    def __repr__(self) -> str:  # pragma: no cover
        return f"<InvestigatorProfile {self.display_name!r} trials={self.trial_count}>"


class Catalyst(Base):
    """A dated forward-looking competitive event for the catalyst calendar."""

    __tablename__ = "catalysts"
    __table_args__ = (UniqueConstraint("dedup_key", name="uq_catalysts_dedup_key"),)

    id = Column(PGUUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    event_date = Column(Date, nullable=False, index=True)
    # How precise event_date is: "day" | "month" | "quarter" | "half" | "year".
    date_precision = Column(String(16), nullable=False, default="month")
    # The honest readout window event_date falls in, derived from date_precision
    # (S010 P033 — a "Q3 2026" catalyst is a band, never a fake point).
    window_start = Column(Date, nullable=True)
    window_end = Column(Date, nullable=True)
    # Lifecycle: scheduled | occurred | cancelled | slipped (S010/S011 P033).
    status = Column(String(16), nullable=False, default="scheduled", index=True)
    # The previously stored event_date when the date moved >= 14 days (slip tracking).
    prev_event_date = Column(Date, nullable=True)
    # Impact assessment (slice 3.3 — D05 P037 S001): {magnitude, severity_tier,
    # affected_assets, so_what, computed_at} computed by app.catalyst_impact
    # (rule-based magnitude + competes_with read-through). Null until scored.
    impact = Column(JSONB, nullable=True)
    # trial_readout | pdufa | conference | data_presentation | earnings | other
    catalyst_type = Column(String(48), nullable=False, index=True)
    title = Column(Text, nullable=False)
    company = Column(String(512), nullable=True, index=True)
    asset = Column(String(512), nullable=True)
    indication = Column(String(32), nullable=True, index=True)
    nct_id = Column(String(32), nullable=True)
    url = Column(String(1024), nullable=True)
    # fda (authoritative, slice 4.2) | ct_gov | corpus_llm — see
    # app.catalyst_precedence.SOURCE_RANK for the override order.
    source = Column(String(32), nullable=False, default="ct_gov")
    confidence = Column(Float, nullable=True)
    # Authoritative precedence (slice 4.2 — P076-S006/P035-S001): when a
    # confirmed FDA date lands, same-subject catalysts from lower-rank sources
    # point here instead of being deleted (history kept; list API hides them
    # by default). Logical reference to catalysts.id (no self-FK by design —
    # matches the article_id convention above).
    superseded_by = Column(PGUUID(as_uuid=True), nullable=True, index=True)
    # Logical reference to articles.id (no enforced FK — articles is a
    # TimescaleDB hypertable and can't be an FK target).
    article_id = Column(PGUUID(as_uuid=True), nullable=True, index=True)
    # Stable identity so a re-refresh upserts instead of duplicating.
    dedup_key = Column(String(256), nullable=False, index=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=True
    )

    def __repr__(self) -> str:  # pragma: no cover
        return f"<Catalyst {self.event_date} {self.catalyst_type} {self.title!r:.40}>"


class Signal(Base):
    """A detected *change* in the landscape — the unit of the 'what changed' feed."""

    __tablename__ = "signals"
    __table_args__ = (UniqueConstraint("dedup_key", name="uq_signals_dedup_key"),)

    id = Column(PGUUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    # new_entrant | volume_spike | high_impact_event | trial_status_change
    signal_type = Column(String(48), nullable=False, index=True)
    entity_type = Column(String(32), nullable=True)  # company / product / molecule
    entity_value = Column(String(512), nullable=True, index=True)
    asset = Column(String(512), nullable=True)
    indication = Column(String(32), nullable=True, index=True)
    score = Column(Float, nullable=False, default=0.0, index=True)
    title = Column(Text, nullable=False)
    why = Column(Text, nullable=True)  # one-line "why this matters"
    # Logical reference to articles.id (no enforced FK — hypertable target).
    article_id = Column(PGUUID(as_uuid=True), nullable=True, index=True)
    url = Column(String(1024), nullable=True)
    window_days = Column(Integer, nullable=True)
    meta = Column(JSONB, nullable=True)
    detected_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False, index=True)
    dedup_key = Column(String(256), nullable=False, index=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    def __repr__(self) -> str:  # pragma: no cover
        return f"<Signal {self.signal_type} {self.entity_value!r} score={self.score}>"

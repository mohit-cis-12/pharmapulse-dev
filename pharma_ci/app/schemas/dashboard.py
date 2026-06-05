"""Pydantic schemas for the pipeline dashboard."""
from __future__ import annotations

from pydantic import BaseModel, Field


class FunnelStats(BaseModel):
    """The 3-stage filtering funnel — counts at each stage."""

    raw_documents_ingested: int = 0
    articles_total: int = 0
    stage_a_keyword_passed: int = 0
    stage_b_ner_passed: int = 0
    stage_c_llm_passed: int = 0
    enriched: int = 0
    alerts_generated: int = 0


class Last24hStats(BaseModel):
    """Rolling 24-hour activity counters."""

    raw_documents: int = 0
    articles: int = 0
    alerts: int = 0


class SourceHealthStats(BaseModel):
    """Source fleet health snapshot."""

    total: int = 0
    active: int = 0
    paused: int = 0
    degraded: int = 0
    failed: int = 0
    failed_last_24h: int = 0


class DashboardStats(BaseModel):
    """Everything the pipeline dashboard landing screen needs."""

    funnel: FunnelStats
    last_24h: Last24hStats
    sources: SourceHealthStats
    articles_by_status: dict[str, int] = Field(default_factory=dict)
    alerts_by_status: dict[str, int] = Field(default_factory=dict)
    review_queue_depth: int = 0
    # Pending-review alert counts split by indication (MASH / AUD / ALD).
    review_queue_by_indication: dict[str, int] = Field(default_factory=dict)

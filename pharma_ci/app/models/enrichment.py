"""Filtering and AI-enrichment models — the filter log, AI analysis and embeddings."""
from __future__ import annotations

import enum
import uuid

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    Boolean,
    Column,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
)
from sqlalchemy import Enum as SQLEnum
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.sql import func

from app.database import Base


class FilterLogStage(str, enum.Enum):
    a_keyword = "a_keyword"
    b_ner = "b_ner"
    c_llm = "c_llm"


class FilterResult(str, enum.Enum):
    passed = "pass"
    failed = "fail"


class Priority(str, enum.Enum):
    high = "high"
    medium = "medium"
    low = "low"
    ignore = "ignore"


class PriorityLLMSignal(str, enum.Enum):
    high = "high"
    medium = "medium"
    low = "low"


class ArticleFilterLog(Base):
    """Audit row for every pass through one of the three filter stages."""

    __tablename__ = "article_filter_log"

    id = Column(PGUUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    article_id = Column(
        PGUUID(as_uuid=True),
        ForeignKey("articles.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    stage = Column(SQLEnum(FilterLogStage, name="filter_log_stage_enum"), nullable=True)
    # FilterResult member names (passed/failed) differ from their DB values
    # (pass/fail) because ``pass`` is a Python keyword — store the values.
    result = Column(
        SQLEnum(
            FilterResult,
            name="filter_result_enum",
            values_callable=lambda enum_cls: [m.value for m in enum_cls],
        ),
        nullable=True,
    )
    reason = Column(Text, nullable=True)
    matched_keywords = Column(ARRAY(String), nullable=True)
    entities_found = Column(JSONB, nullable=True)
    llm_response = Column(JSONB, nullable=True)
    processing_time_ms = Column(Integer, nullable=True)
    model_used = Column(String(100), nullable=True)
    created_at = Column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    def __repr__(self) -> str:
        return (
            f"<ArticleFilterLog id={self.id} stage={self.stage} "
            f"result={self.result}>"
        )


class ArticleAIAnalysis(Base):
    """Structured LLM enrichment output for an article (one row per article)."""

    __tablename__ = "article_ai_analysis"

    id = Column(PGUUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    article_id = Column(
        PGUUID(as_uuid=True),
        ForeignKey("articles.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
        index=True,
    )
    headline = Column(Text, nullable=True)
    summary = Column(Text, nullable=True)
    key_facts = Column(JSONB, nullable=True)
    event_type = Column(String(100), nullable=True)
    companies = Column(JSONB, nullable=True)
    products = Column(ARRAY(String), nullable=True)
    molecules = Column(ARRAY(String), nullable=True)
    therapy_areas = Column(ARRAY(String), nullable=True)
    # `indications` is the ASSIGNED indication(s) — content-first (S012): the
    # validated content guess wins; the feed key is only a fallback prior.
    # `content_indications` is the raw content-derived guess (what the article is
    # actually ABOUT, from title/body terms); intelligence breakdowns use this so
    # a T2D/obesity item surfaced by the MASH feed no longer counts as MASH.
    indications = Column(ARRAY(String), nullable=True)
    content_indications = Column(ARRAY(String), nullable=True)
    # Provenance for the indication assignment (S012) — how `indications` was
    # decided, with what confidence, and which feed the article arrived on.
    indication_source = Column(  # content | feed_prior | manual
        String(16), nullable=False, default="feed_prior"
    )
    indication_confidence = Column(Float, nullable=True)
    feed_prior = Column(String(32), nullable=True)  # the surfacing feed key
    geography = Column(ARRAY(String), nullable=True)
    regulatory_body = Column(String(100), nullable=True)
    trial_ids = Column(ARRAY(String), nullable=True)
    trial_phase = Column(String(50), nullable=True)
    competitive_implications = Column(Text, nullable=True)
    affected_assets = Column(ARRAY(String), nullable=True)
    # --- Feed redesign (Phase 0) -------------------------------------------
    # True when the feed's asset/indication is the article's SUBJECT, false when
    # it is only a passing/exclusion-criteria mention. Powers the relevance gate
    # that drops CT.gov "alcohol-in-exclusion-criteria" oncology trials.
    subject_match = Column(Boolean, nullable=True)
    # Transparent 0-100 materiality score (see app/materiality.py). Drives the
    # feed's materiality badge and the Coverage console's min-materiality slider.
    materiality = Column(Integer, nullable=True, index=True)
    priority = Column(SQLEnum(Priority, name="priority_enum"), nullable=True)
    priority_score = Column(Integer, nullable=True)
    priority_llm_signal = Column(
        SQLEnum(PriorityLLMSignal, name="priority_llm_signal_enum"), nullable=True
    )
    priority_reasoning = Column(Text, nullable=True)
    business_impact = Column(Text, nullable=True)
    recommended_action = Column(Text, nullable=True)
    confidence_score = Column(Float, nullable=True)
    model_version = Column(String(100), nullable=True)
    prompt_version = Column(String(50), nullable=True)
    processing_time_ms = Column(Integer, nullable=True)
    tokens_used = Column(Integer, nullable=True)
    created_at = Column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at = Column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=True,
    )

    def __repr__(self) -> str:
        return (
            f"<ArticleAIAnalysis id={self.id} article_id={self.article_id} "
            f"priority={self.priority}>"
        )


class ArticleEmbedding(Base):
    """Dense vector embedding for semantic search / semantic dedup."""

    __tablename__ = "article_embeddings"

    id = Column(PGUUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    article_id = Column(
        PGUUID(as_uuid=True),
        ForeignKey("articles.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    embedding = Column(Vector(1024), nullable=True)
    model_name = Column(String(100), nullable=True)
    created_at = Column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    def __repr__(self) -> str:
        return (
            f"<ArticleEmbedding id={self.id} article_id={self.article_id} "
            f"model={self.model_name!r}>"
        )

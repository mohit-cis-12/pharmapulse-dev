"""Source registry models — the 1000 monitored sources and their crawl runs."""
from __future__ import annotations

import enum
import uuid

from sqlalchemy import (
    BigInteger,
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


class SourceType(str, enum.Enum):
    regulator = "regulator"
    company = "company"
    news = "news"
    clinical = "clinical"
    patent = "patent"
    investor = "investor"


class ScrapingMethod(str, enum.Enum):
    api = "api"
    rss = "rss"
    scrapy = "scrapy"
    playwright = "playwright"


class SourceStatus(str, enum.Enum):
    active = "active"
    paused = "paused"
    failed = "failed"
    degraded = "degraded"


class CrawlRunStatus(str, enum.Enum):
    running = "running"
    success = "success"
    failed = "failed"
    partial = "partial"


class Source(Base):
    """A single monitored intelligence source."""

    __tablename__ = "sources"

    id = Column(PGUUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    name = Column(String(255), nullable=False)
    url = Column(String(2048), nullable=False, unique=True)
    source_type = Column(
        SQLEnum(SourceType, name="source_type_enum"), nullable=False
    )
    country = Column(String(10), nullable=True)
    company_mapping = Column(String(255), nullable=True)
    therapy_areas = Column(ARRAY(String), nullable=True)
    crawl_frequency_minutes = Column(Integer, nullable=False, default=60)
    scraping_method = Column(
        SQLEnum(ScrapingMethod, name="scraping_method_enum"),
        nullable=False,
        index=True,
    )
    parser_class = Column(String(255), nullable=True)
    use_generic_parser = Column(Boolean, nullable=False, default=True)
    status = Column(
        SQLEnum(SourceStatus, name="source_status_enum"),
        nullable=False,
        default=SourceStatus.active,
        index=True,
    )
    trust_score = Column(Integer, nullable=False)
    requires_proxy = Column(Boolean, nullable=False, default=False)
    proxy_group = Column(String(100), nullable=True)
    rate_limit_per_minute = Column(Integer, nullable=False, default=10)
    respect_robots_txt = Column(Boolean, nullable=False, default=True)
    custom_headers = Column(JSONB, nullable=True)
    auth_config = Column(JSONB, nullable=True)
    # Per-source listing-crawl config for the multi-step monitor. Keys (all
    # optional): mode ('auto'|'css'|'llm'), item_selector / link_selector /
    # date_selector (CSS), feed_key (MASH/AUD/ALD), recency_hours, force_browser,
    # provider / model (Scrapegraph-ai LLM). Read by crawler.spiders.listing_spider.
    scrapegraph_config = Column(JSONB, nullable=True)
    # Groups sources into crawl batches (e.g. 'batch_a') for staggered scheduling.
    crawl_batch_group = Column(String(100), nullable=True, index=True)
    # Auto-calculated 0.0-1.0: successful extractions / total attempts.
    parser_quality_score = Column(Float, nullable=True)
    last_checked_at = Column(DateTime(timezone=True), nullable=True)
    last_success_at = Column(DateTime(timezone=True), nullable=True)
    failure_count = Column(Integer, nullable=False, default=0)
    consecutive_failures = Column(Integer, nullable=False, default=0)
    # Weekly DOM fingerprint for structure-change detection.
    dom_signature = Column(Text, nullable=True)
    dom_last_checked = Column(DateTime(timezone=True), nullable=True)
    # Set when a source-health alert was sent for the current unhealthy episode;
    # cleared on recovery — so the monitor alerts on transitions, not hourly.
    health_notified_at = Column(DateTime(timezone=True), nullable=True)
    # Last time the weekly auto-repair job searched for a replacement URL for this
    # source — throttles retries so a still-broken source isn't re-searched (and
    # doesn't re-burn search-API budget) more often than source_repair_retry_days.
    last_repair_attempted_at = Column(DateTime(timezone=True), nullable=True)
    notes = Column(Text, nullable=True)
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
        return f"<Source id={self.id} name={self.name!r} status={self.status}>"


class SourceCrawlRun(Base):
    """One execution of a crawl for a given source. TimescaleDB hypertable on started_at."""

    __tablename__ = "source_crawl_runs"

    id = Column(PGUUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    source_id = Column(
        PGUUID(as_uuid=True),
        ForeignKey("sources.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    started_at = Column(DateTime(timezone=True), nullable=False, default=func.now())
    finished_at = Column(DateTime(timezone=True), nullable=True)
    status = Column(SQLEnum(CrawlRunStatus, name="crawl_run_status_enum"), nullable=True)
    urls_found = Column(Integer, nullable=False, default=0)
    urls_new = Column(Integer, nullable=False, default=0)
    urls_duplicate = Column(Integer, nullable=False, default=0)
    urls_filtered_out = Column(Integer, nullable=False, default=0)
    bytes_downloaded = Column(BigInteger, nullable=False, default=0)
    proxy_used = Column(Boolean, nullable=False, default=False)
    error = Column(Text, nullable=True)
    # Which Celery worker executed this run.
    worker_id = Column(String(255), nullable=True)
    created_at = Column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    def __repr__(self) -> str:
        return (
            f"<SourceCrawlRun id={self.id} source_id={self.source_id} "
            f"status={self.status}>"
        )

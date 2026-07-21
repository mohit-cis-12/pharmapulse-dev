"""Pydantic schemas for the sources API."""
from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, field_serializer

from app.crypto import redact_config
from app.models.source import (
    CrawlRunStatus,
    ScrapingMethod,
    SourceStatus,
    SourceType,
)


class SourceCrawlRunRead(BaseModel):
    """A single crawl run as returned by the API."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    source_id: uuid.UUID
    started_at: datetime | None = None
    finished_at: datetime | None = None
    status: CrawlRunStatus | None = None
    urls_found: int = 0
    urls_new: int = 0
    urls_duplicate: int = 0
    urls_filtered_out: int = 0
    bytes_downloaded: int = 0
    proxy_used: bool = False
    error: str | None = None
    worker_id: str | None = None
    created_at: datetime


class SourceRead(BaseModel):
    """Full source representation."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    url: str
    source_type: SourceType
    country: str | None = None
    company_mapping: str | None = None
    therapy_areas: list[str] | None = None
    # The indication feeds this source supplies, read from the authoritative
    # ``source_feeds`` N:M plane. A source can feed many indications at once
    # (e.g. one FDA page → BC_HRP + AUD + ALD). Populated by the API endpoints.
    feed_keys: list[str] | None = None
    crawl_frequency_minutes: int
    scraping_method: ScrapingMethod
    parser_class: str | None = None
    use_generic_parser: bool
    status: SourceStatus
    trust_score: int
    requires_proxy: bool
    proxy_group: str | None = None
    rate_limit_per_minute: int
    respect_robots_txt: bool
    custom_headers: dict | None = None
    auth_config: dict | None = None
    scrapegraph_config: dict | None = None
    crawl_batch_group: str | None = None
    parser_quality_score: float | None = None
    last_checked_at: datetime | None = None
    last_success_at: datetime | None = None
    failure_count: int
    consecutive_failures: int
    dom_signature: str | None = None
    dom_last_checked: datetime | None = None
    notes: str | None = None
    created_at: datetime
    updated_at: datetime | None = None

    # These three columns are free-form JSON that may carry a per-source credential
    # (listing_spider reads scrapegraph_config["api_key"]; pubmed.py reads
    # auth_config["api_key"]; custom_headers can hold an Authorization header). They
    # used to be serialised VERBATIM, which is how `GET /sources` came to hand out
    # credentials. Redacting in a serializer rather than in each handler makes it
    # structural: list, detail, create and update all inherit it, and a future endpoint
    # returning SourceRead cannot reintroduce the leak by forgetting to strip them.
    # SourceDetail subclasses SourceRead, so it is covered too.
    @field_serializer("scrapegraph_config", "auth_config", "custom_headers")
    def _redact_secrets(self, value: dict | None) -> dict | None:
        return redact_config(value)


class SourceDetail(SourceRead):
    """A source plus its most recent crawl run."""

    latest_crawl_run: SourceCrawlRunRead | None = None


class SourceList(BaseModel):
    """Paginated list of sources."""

    total: int
    limit: int
    offset: int
    items: list[SourceRead]


class SourceStatusUpdate(BaseModel):
    """Body for PATCH /sources/{id}/status."""

    status: SourceStatus


class SourceStatsSummary(BaseModel):
    """Aggregate counts for the sources fleet."""

    count_by_status: dict[str, int] = Field(default_factory=dict)
    count_by_type: dict[str, int] = Field(default_factory=dict)
    count_by_batch_group: dict[str, int] = Field(default_factory=dict)
    total_active_sources: int = 0
    sources_failed_last_24h: int = 0


class SourceCreate(BaseModel):
    """Body for POST /sources — create a new source."""

    name: str
    url: str
    source_type: SourceType
    scraping_method: ScrapingMethod
    trust_score: int = Field(ge=1, le=10)
    country: str | None = None
    company_mapping: str | None = None
    therapy_areas: list[str] | None = None
    # Indication feeds this source supplies. When provided, the API syncs the
    # ``source_feeds`` N:M plane (add/remove links) so the source routes to EVERY
    # listed feed — not just one. Each key is validated against the live registry.
    feed_keys: list[str] | None = None
    crawl_frequency_minutes: int = 60
    crawl_batch_group: str | None = None
    parser_class: str | None = None
    use_generic_parser: bool = True
    rate_limit_per_minute: int = 10
    requires_proxy: bool = False
    # Listing-crawl config for the multi-step monitor: mode (auto/css/llm),
    # feed_key (MASH/AUD/ALD), recency_hours, force_browser, CSS selectors, LLM
    # provider/model. See crawler.spiders.listing_spider for the full contract.
    scrapegraph_config: dict | None = None
    notes: str | None = None
    status: SourceStatus = SourceStatus.active


class SourceUpdate(BaseModel):
    """Body for PATCH /sources/{id} — all fields optional."""

    name: str | None = None
    url: str | None = None
    source_type: SourceType | None = None
    scraping_method: ScrapingMethod | None = None
    trust_score: int | None = None
    country: str | None = None
    company_mapping: str | None = None
    therapy_areas: list[str] | None = None
    # Replace the source's full set of indication-feed links. When present, the
    # API syncs ``source_feeds`` to exactly these keys (links added/removed) so a
    # source can be (un)assigned to multiple indications at once.
    feed_keys: list[str] | None = None
    crawl_frequency_minutes: int | None = None
    crawl_batch_group: str | None = None
    parser_class: str | None = None
    use_generic_parser: bool | None = None
    rate_limit_per_minute: int | None = None
    requires_proxy: bool | None = None
    scrapegraph_config: dict | None = None
    notes: str | None = None
    status: SourceStatus | None = None


class ScrapeQueuedResponse(BaseModel):
    """Response from POST /sources/{id}/scrape."""

    queued: bool
    task_id: str
    source_id: str

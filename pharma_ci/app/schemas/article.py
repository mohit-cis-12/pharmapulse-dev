"""Pydantic schemas for articles and their enrichment."""
from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, model_validator

from app.models.article import ArticleStatus, DedupLevel, EntityType, FilterStage
from app.models.enrichment import Priority
from app.schemas.feed import RelatedArticle, TrialChangeSidecar


class ArticleEntityRead(BaseModel):
    """An entity extracted from an article."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    article_id: uuid.UUID
    entity_type: EntityType | None = None
    entity_value: str | None = None
    normalized_value: str | None = None
    confidence: float | None = None
    created_at: datetime


class ArticleAIAnalysisRead(BaseModel):
    """Structured LLM enrichment output."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    article_id: uuid.UUID
    headline: str | None = None
    summary: str | None = None
    key_facts: dict | list | None = None
    event_type: str | None = None
    companies: dict | list | None = None
    products: list[str] | None = None
    molecules: list[str] | None = None
    therapy_areas: list[str] | None = None
    indications: list[str] | None = None
    # Indication provenance (S012): how `indications` was assigned —
    # content | feed_prior | manual — with confidence and the surfacing feed.
    indication_source: str | None = None
    indication_confidence: float | None = None
    feed_prior: str | None = None
    geography: list[str] | None = None
    regulatory_body: str | None = None
    trial_ids: list[str] | None = None
    trial_phase: str | None = None
    competitive_implications: str | None = None
    affected_assets: list[str] | None = None
    priority: Priority | None = None
    priority_score: int | None = None
    priority_reasoning: str | None = None
    business_impact: str | None = None
    recommended_action: str | None = None
    confidence_score: float | None = None
    model_version: str | None = None
    created_at: datetime


class ArticleRead(BaseModel):
    """An article as returned by the API."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    source_id: uuid.UUID | None = None
    raw_doc_id: uuid.UUID | None = None
    url: str
    canonical_url: str | None = None
    title: str
    author: str | None = None
    published_at: datetime | None = None
    scraped_at: datetime | None = None
    language: str = "en"
    word_count: int | None = None
    status: ArticleStatus
    filter_stage_reached: FilterStage | None = None
    duplicate_of: uuid.UUID | None = None
    dedup_level: DedupLevel | None = None
    similarity_score: float | None = None
    created_at: datetime
    updated_at: datetime | None = None

    @model_validator(mode="after")
    def _prefer_canonical_url(self) -> ArticleRead:
        # Articles created from Google News RSS start out with a redirect
        # URL in `url`; once full-text extraction resolves the publisher
        # URL it lands in `canonical_url`. Always serve the publisher URL
        # so the UI's "source" link bypasses Google's bot-block endpoint.
        if self.canonical_url:
            self.url = self.canonical_url
        return self


class ArticleDetail(ArticleRead):
    """An article plus enrichment, entities and its dedup cluster."""

    cleaned_text: str | None = None
    ai_analysis: ArticleAIAnalysisRead | None = None
    entities: list[ArticleEntityRead] = []
    # Semantic-dedup cluster. ``duplicates`` is populated when this article is
    # a primary; ``primary`` when this article is itself a duplicate.
    duplicates: list[RelatedArticle] = []
    primary: RelatedArticle | None = None
    # For CT.gov trial-update articles: the exact version-to-version change
    # (status / dates / enrollment / locations …), matched by the trial's NCT.
    trial_change: TrialChangeSidecar | None = None
    #: Did a ticked [topic x band] criteria cell fire for this article, on any feed it belongs
    #: to? The detail page used to hardcode this false because the field did not exist, so a
    #: story showing a red Alert chip in the feed showed a plain band on its own page.
    is_alert: bool = False
    #: The topics that matched, and the matcher's sentence — the explain surface the platform
    #: has never had for either of its old scores.
    alert_topics: list[str] = []
    alert_reasoning: str | None = None


class ArticleList(BaseModel):
    """Paginated list of articles."""

    total: int
    limit: int
    offset: int
    items: list[ArticleRead]

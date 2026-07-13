"""Article models — cleaned, deduplicated content and extracted entities."""
from __future__ import annotations

import enum
import uuid

from sqlalchemy import (
    Column,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
)
from sqlalchemy import Enum as SQLEnum
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.sql import func

from app.database import Base


class ArticleStatus(str, enum.Enum):
    new = "new"
    processing = "processing"
    processed = "processed"
    duplicate = "duplicate"
    filtered_out = "filtered_out"
    failed = "failed"


class FilterStage(str, enum.Enum):
    a_keyword = "a_keyword"
    b_ner = "b_ner"
    c_llm = "c_llm"
    passed_all = "passed_all"


class DedupLevel(str, enum.Enum):
    url = "url"
    content = "content"
    semantic = "semantic"


class EntityType(str, enum.Enum):
    company = "company"
    product = "product"
    molecule = "molecule"
    therapy_area = "therapy_area"
    indication = "indication"
    regulator = "regulator"
    geography = "geography"
    trial_id = "trial_id"
    person = "person"


class EntitySource(str, enum.Enum):
    ner = "ner"
    llm = "llm"
    keyword = "keyword"
    manual = "manual"


class Article(Base):
    """A normalised article. TimescaleDB hypertable on scraped_at."""

    __tablename__ = "articles"

    id = Column(PGUUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    source_id = Column(
        PGUUID(as_uuid=True),
        ForeignKey("sources.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    raw_doc_id = Column(
        PGUUID(as_uuid=True),
        ForeignKey("raw_documents.id", ondelete="SET NULL"),
        nullable=True,
    )
    url = Column(String(2048), nullable=False)
    canonical_url = Column(String(2048), nullable=True, index=True)
    title = Column(Text, nullable=False)
    author = Column(String(512), nullable=True)
    published_at = Column(DateTime(timezone=True), nullable=True, index=True)
    scraped_at = Column(DateTime(timezone=True), nullable=False, default=func.now())
    cleaned_text = Column(Text, nullable=True)
    # Detected language of the ORIGINAL title/body (ISO code, e.g. 'zh-cn'/'ja'/'ko') and the
    # English translation of cleaned_text — populated by app.translation.ensure_english for
    # non-English articles so the relevance gate + content routing (which keyword-match English
    # drug/disease vocabulary) can read them. NULL for English content. Columns pre-exist in the DB.
    detected_lang = Column(String(8), nullable=True)
    cleaned_text_en = Column(Text, nullable=True)
    content_hash = Column(String(64), nullable=True, index=True)
    language = Column(String(10), nullable=False, default="en")
    word_count = Column(Integer, nullable=True)
    status = Column(
        SQLEnum(ArticleStatus, name="article_status_enum"),
        nullable=False,
        default=ArticleStatus.new,
        index=True,
    )
    # Tracks which filter stage the article reached (and was killed at, or passed).
    filter_stage_reached = Column(
        SQLEnum(FilterStage, name="filter_stage_enum"), nullable=True, index=True
    )
    duplicate_of = Column(
        PGUUID(as_uuid=True),
        ForeignKey("articles.id", ondelete="SET NULL"),
        nullable=True,
    )
    dedup_level = Column(SQLEnum(DedupLevel, name="dedup_level_enum"), nullable=True)
    similarity_score = Column(Float, nullable=True)
    # Which Manage-Keywords feed surfaced this article (MASH / AUD / ALD).
    # The query itself is the indication filter, so we don't need the LLM to
    # guess; this column is what the feed API filters on.
    feed_key = Column(String(32), nullable=True, index=True)
    # The Manage-Keywords row's priority (low/medium/high) — copied here so
    # the LLM doesn't need to re-derive priority from scratch.
    keyword_priority = Column(String(16), nullable=True)
    keyword_group = Column(Integer, nullable=True)
    # The publisher name from the RSS <source> tag (Google News fills this).
    # Surfaced in the UI's "Posted on …" line when no Source row exists.
    publisher = Column(String(512), nullable=True)
    # --- Feed redesign (Phase 0) -------------------------------------------
    # The TRUE development date — what the feed sorts and displays on. For news
    # this equals published_at; for trial updates it is the date the material
    # change happened (NOT the CT.gov record-edit date). Falls back to
    # published_at, then scraped_at, at read time when null.
    event_date = Column(DateTime(timezone=True), nullable=True, index=True)
    # news | trial_update | filing | conference — drives the feed's content-type
    # chips and the Coverage console's content-type filter.
    content_type = Column(String(32), nullable=True, index=True)
    # Reader-facing feed-category bucket (one of app.materiality.FEED_CATEGORY_VALUES:
    # news | company_pr | newswire | regulatory | filing | pubmed | clinical_trial |
    # conference). Denormalised at enrichment via derive_feed_category() so the feed's
    # category filter is a single indexed IN() — no query-time host matching. NULL is
    # treated as 'news' at read time (the safe fallback bucket).
    feed_category = Column(String(32), nullable=True, index=True)
    # Source trust tier: 1 primary (company PR, SEC, FDA, CT.gov, journal),
    # 2 trade press, 3 aggregator/syndication. Null = unknown.
    source_tier = Column(Integer, nullable=True)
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
        return f"<Article id={self.id} title={self.title!r:.60} status={self.status}>"


class ArticleEntity(Base):
    """An entity extracted from an article (NER, LLM, keyword or manual)."""

    __tablename__ = "article_entities"

    id = Column(PGUUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    article_id = Column(
        PGUUID(as_uuid=True),
        ForeignKey("articles.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    entity_type = Column(
        SQLEnum(EntityType, name="entity_type_enum"), nullable=True, index=True
    )
    entity_value = Column(String(512), nullable=True)
    normalized_value = Column(String(512), nullable=True, index=True)
    confidence = Column(Float, nullable=True)
    source = Column(SQLEnum(EntitySource, name="entity_source_enum"), nullable=True)
    created_at = Column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    def __repr__(self) -> str:
        return (
            f"<ArticleEntity id={self.id} type={self.entity_type} "
            f"value={self.entity_value!r}>"
        )

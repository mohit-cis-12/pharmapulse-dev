"""Raw document model — every fetched URL before it becomes a clean article."""
from __future__ import annotations

import enum
import uuid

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
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.sql import func

from app.database import Base


class ExtractionMethod(str, enum.Enum):
    rss = "rss"
    api = "api"
    trafilatura = "trafilatura"
    custom_parser = "custom_parser"
    playwright = "playwright"


class ExtractionStatus(str, enum.Enum):
    pending = "pending"
    success = "success"
    failed = "failed"


class RawDocument(Base):
    """Raw fetched content. Heavy payloads live in S3; only paths are stored here.

    TimescaleDB hypertable on fetched_at.
    """

    __tablename__ = "raw_documents"

    id = Column(PGUUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    source_id = Column(
        PGUUID(as_uuid=True),
        ForeignKey("sources.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    url = Column(String(2048), nullable=False)
    # SHA-256 of the normalised URL (UTM params, trailing slash, fragment stripped).
    url_hash = Column(String(64), nullable=True, unique=True, index=True)
    # S3/MinIO object path — raw HTML is never stored in the DB.
    raw_html_path = Column(String(1024), nullable=True)
    # trafilatura (or fallback parser) output.
    extracted_text = Column(Text, nullable=True)
    fetched_at = Column(DateTime(timezone=True), nullable=False, default=func.now())
    http_status = Column(Integer, nullable=True)
    # SHA-256 of the first 2000 chars of cleaned text — content-level dedup key.
    content_hash = Column(String(64), nullable=True, index=True)
    screenshot_path = Column(String(1024), nullable=True)
    pdf_path = Column(String(1024), nullable=True)
    extraction_method = Column(
        SQLEnum(ExtractionMethod, name="extraction_method_enum"), nullable=True
    )
    # 0.0-1.0, auto-scored by the parser.
    extraction_quality_score = Column(Float, nullable=True)
    word_count = Column(Integer, nullable=True)
    language = Column(String(10), nullable=True)
    is_pdf = Column(Boolean, nullable=False, default=False)
    extraction_status = Column(
        SQLEnum(ExtractionStatus, name="extraction_status_enum"),
        nullable=False,
        default=ExtractionStatus.pending,
        index=True,
    )
    created_at = Column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    def __repr__(self) -> str:
        return (
            f"<RawDocument id={self.id} url={self.url!r} "
            f"status={self.extraction_status}>"
        )

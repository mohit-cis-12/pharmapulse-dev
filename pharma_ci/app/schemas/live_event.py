"""CI Scientists Live — event calendar-CRUD schemas (DOCS 05 §1)."""
from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field

# event_type enum (04 §2 / 05 §1).
EVENT_TYPES: set[str] = {
    "earnings_call", "investor_conference", "medical_congress",
    "kol_webinar", "rd_day", "other",
}


class LiveEventCreate(BaseModel):
    title: str = Field(..., min_length=1, max_length=1024)
    company: str | None = Field(None, max_length=256)
    ticker: str | None = Field(None, max_length=16)
    event_type: str = "earnings_call"
    feed_keys: list[str] = Field(..., min_length=1)
    # Local wall-clock datetime as entered (naive ISO, e.g. "2026-07-29T17:00:00")
    # + IANA timezone → converted to UTC once at save (11 §2).
    starts_at_local: str
    timezone: str = "Asia/Kolkata"
    duration_min: int = Field(60, ge=1, le=1440)
    webcast_url: str | None = None
    notes: str | None = None
    embargo_at: datetime | None = None
    config: dict = Field(default_factory=dict)


class LiveEventUpdate(BaseModel):
    """Partial update — every field optional (05 §1 PATCH)."""

    title: str | None = Field(None, min_length=1, max_length=1024)
    company: str | None = Field(None, max_length=256)
    ticker: str | None = Field(None, max_length=16)
    event_type: str | None = None
    feed_keys: list[str] | None = None
    starts_at_local: str | None = None
    timezone: str | None = None
    duration_min: int | None = Field(None, ge=1, le=1440)
    webcast_url: str | None = None
    notes: str | None = None
    embargo_at: datetime | None = None
    config: dict | None = None


class LiveEventOut(BaseModel):
    id: str
    title: str
    company: str | None
    ticker: str | None
    event_type: str
    feed_keys: list[str]
    starts_at: datetime               # UTC
    starts_at_local: str              # rendered in the saved timezone
    timezone: str
    duration_min: int
    webcast_url: str | None
    notes: str | None
    status: str
    embargo_at: datetime | None
    config: dict
    article_id: str | None
    active_session_id: str | None
    catalyst_id: str | None
    created_by: str | None
    created_at: datetime
    updated_at: datetime


class LiveEventList(BaseModel):
    items: list[LiveEventOut]
    total: int

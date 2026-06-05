"""Schemas for the entities / competitor-intelligence API."""
from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel


class EntityListItem(BaseModel):
    entity_type: str
    name: str  # canonical (normalized_value)
    article_count: int
    last_seen: datetime | None


class EntityArticleItem(BaseModel):
    id: str
    title: str | None
    url: str | None
    source_name: str | None
    published_at: datetime | None
    created_at: datetime | None
    priority: str | None
    event_type: str | None
    indications: list[str]
    summary: str | None


class EntityStat(BaseModel):
    label: str
    count: int


class EntityIntelItem(BaseModel):
    id: str
    fact: str
    category: str | None
    source_label: str | None
    created_at: datetime | None


class EntityDetail(BaseModel):
    entity_type: str
    name: str
    article_count: int
    last_seen: datetime | None
    aliases: list[str]
    by_event_type: list[EntityStat]
    by_indication: list[EntityStat]
    recent_articles: list[EntityArticleItem]
    intel: list[EntityIntelItem] = []

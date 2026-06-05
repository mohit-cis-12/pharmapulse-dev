"""Schemas for per-feed configuration — recipients, keyword rules, alert criteria."""
from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

# ── Recipients ──────────────────────────────────────────────────────────────


class RecipientRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    feed_key: str
    email: str
    role: str | None = None
    hidden: bool = False
    created_at: datetime


class RecipientCreate(BaseModel):
    email: str
    role: str | None = None
    hidden: bool = False


# ── Keyword rules ───────────────────────────────────────────────────────────


class KeywordRuleRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    feed_key: str
    tab: str
    terms: dict
    priority: str
    group_no: int
    position: int


class KeywordRuleInput(BaseModel):
    terms: dict = Field(default_factory=dict)
    priority: str = "medium"
    group_no: int = 1
    position: int = 0


class KeywordRulesBulkSave(BaseModel):
    """Full replace of one tab's rules — what the 'Save changes' button sends."""

    rules: list[KeywordRuleInput] = Field(default_factory=list)


class KeywordRulesList(BaseModel):
    feed_key: str
    tab: str
    rules: list[KeywordRuleRead]


# ── Alert criteria ──────────────────────────────────────────────────────────


class AlertTopicRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    section: str
    label: str
    position: int
    is_custom: bool


class AlertTopicCreate(BaseModel):
    section: str
    label: str


class CriterionCell(BaseModel):
    """One checked (topic, competition-group) cell."""

    topic_id: uuid.UUID
    group_no: int


class CompetitionGroup(BaseModel):
    """One Competition Group (matrix column) and its member companies."""

    group_no: int
    name: str | None = None
    companies: list[str] = Field(default_factory=list)


class AlertCriteriaState(BaseModel):
    topics: list[AlertTopicRead]
    selections: list[CriterionCell]
    filters: dict
    groups: list[CompetitionGroup] = Field(default_factory=list)


class AlertCriteriaSave(BaseModel):
    selections: list[CriterionCell] = Field(default_factory=list)
    filters: dict = Field(default_factory=dict)
    groups: list[CompetitionGroup] = Field(default_factory=list)

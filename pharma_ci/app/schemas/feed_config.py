"""Schemas for per-feed configuration — recipients, keyword rules, alert criteria."""
from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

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
    # Constrained, not free-form. The article inherits this value verbatim as its band, so a typo
    # ("Hgih") no longer degrades gracefully — it maps to no Priority member, and with the
    # materiality badge gone the card would render with a completely empty status row. Reject it
    # at the API boundary instead, where the analyst sees the error.
    priority: Literal["high", "medium", "low"] = "medium"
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
    #: The agreed "what triggers an alert" definition. Shown under the topic on the matrix so an
    #: analyst ticks a defined condition rather than a category they have to interpret.
    trigger: str | None = None
    position: int
    is_custom: bool


class AlertTopicCreate(BaseModel):
    section: str
    label: str


#: The matrix columns. Three, and no `ignore`: a band nothing surfaces under cannot be alerted on.
CRITERIA_BANDS: tuple[str, ...] = ("high", "medium", "low")


class CriterionCell(BaseModel):
    """One checked (topic, band) cell — "alert me on this topic at this importance"."""

    topic_id: uuid.UUID
    band: Literal["high", "medium", "low"]


class CompetitionGroup(BaseModel):
    """One Competition Group and its member companies.

    LEGACY: groups are no longer the matrix columns and no longer decide an alert. The shape is
    kept so existing group definitions round-trip through the screen rather than being silently
    dropped on the next save.
    """

    group_no: int
    name: str | None = None
    companies: list[str] = Field(default_factory=list)


class AlertCriteriaState(BaseModel):
    topics: list[AlertTopicRead]
    selections: list[CriterionCell]
    filters: dict
    bands: list[str] = Field(default_factory=lambda: list(CRITERIA_BANDS))
    groups: list[CompetitionGroup] = Field(default_factory=list)


class AlertCriteriaSave(BaseModel):
    selections: list[CriterionCell] = Field(default_factory=list)
    filters: dict = Field(default_factory=dict)
    groups: list[CompetitionGroup] = Field(default_factory=list)

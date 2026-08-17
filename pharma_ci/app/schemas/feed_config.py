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
    # The STABLE identity of a rule across a save. `id` is not stable: the save path deletes and
    # re-inserts a whole tab, so every UUID churns on every "Save changes". `slug` is the key the
    # config resolver merges on and the key an indication pack owns its rows by — but until it was
    # returned here the UI never received it, so it could not send it back, so every save silently
    # nulled a whole tab's slugs.
    slug: str | None = None
    # Does this rule go out and FETCH, or only judge what arrived? Every rule qualifies; only a
    # flagged one compiles into a Google News query. Returned so the UI can show it — and, more
    # importantly, send it back on save.
    discovery_eligible: bool = True
    # Is the rule live at all? An inactive rule neither discovers NOR qualifies. Returned so the
    # UI can badge a rule an indication pack retired, instead of showing it looking identical to
    # every live rule while it silently matches nothing.
    active: bool = True
    # Which pack lineage owns the row; None means an analyst wrote it and no pack may retire it.
    # Read-only to the UI — surfaced so the screen can say "managed by the AML pack".
    owned_by_pack: str | None = None


class KeywordRuleInput(BaseModel):
    terms: dict = Field(default_factory=dict)
    # Round-tripped so an edit preserves the rule's identity. Absent (a genuinely new row added in
    # the UI) means "mint one from the terms" — see app/api/feed_config.py.
    slug: str | None = None
    # None, not False, is the "not sent" signal. An older client that omits the field must not be
    # read as asking to disable discovery — see the save path for why a reset here is expensive.
    discovery_eligible: bool | None = None
    # Same None-means-not-sent contract, and it matters more here: read as False, an older client
    # would deactivate a whole tab on save; read as True, it would resurrect every rule a pack had
    # retired. Absent means "leave whatever the server already had".
    active: bool | None = None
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

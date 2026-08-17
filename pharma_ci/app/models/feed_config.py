"""Per-feed configuration models — recipients, keyword rules, alert criteria.

A "feed" is identified by its indication key (``MASH`` / ``AUD`` / ``ALD``)
until user-created feeds land. All of these rows are scoped by ``feed_key``.
"""
from __future__ import annotations

import uuid

from sqlalchemy import (
    Boolean,
    Column,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.sql import func

from app.database import Base


class FeedRecipient(Base):
    """An email recipient for a feed's alerts."""

    __tablename__ = "feed_recipients"
    __table_args__ = (
        UniqueConstraint("feed_key", "email", name="uq_feed_recipient"),
    )

    id = Column(PGUUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    feed_key = Column(String(32), nullable=False, index=True)
    email = Column(String(320), nullable=False)
    # 'feed_owner' marks the owner; null is a normal recipient.
    role = Column(String(64), nullable=True)
    # Hidden recipients are BCC'd — they receive alerts but aren't shown to others.
    hidden = Column(Boolean, nullable=False, default=False)
    created_at = Column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class KeywordRule(Base):
    """One row of the Manage-Keywords table — an AND-combination of term cells.

    ``terms`` is a dict of column -> list[str], e.g.
    ``{"asset": ["Resmetirom"], "indication": ["MASH"], "company": ["Madrigal"]}``.
    Columns present depend on ``tab`` (asset / company / trial_id).
    """

    __tablename__ = "keyword_rules"

    id = Column(PGUUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    feed_key = Column(String(32), nullable=False, index=True)
    tab = Column(String(16), nullable=False, default="asset")
    terms = Column(JSONB, nullable=False, default=dict)
    priority = Column(String(16), nullable=False, default="medium")
    group_no = Column(Integer, nullable=False, default=1)
    position = Column(Integer, nullable=False, default=0)
    # Stable per-feed reference (P3 slug-pinning) — the merge key when this rule is templated as a
    # keyword_rules entry (config_resolver list_by_slug). Nullable column owned by
    # add_keyword_alert_slug_columns.py; pinned by seed_keyword_rules.py.
    slug = Column(String(64), nullable=True)
    # Does this rule go out and FETCH, or only judge what arrived? A rule always qualifies —
    # `keyword_rules.rules_for_text` never reads this column, so there is exactly one matching
    # authority. It only decides whether the rule compiles into a Google News query in
    # `query_builder.feed_queries`. Defaults TRUE so every existing rule keeps its behaviour;
    # narrowing is an explicit act. Owned by add_keyword_rule_discovery_eligible.py.
    discovery_eligible = Column(Boolean, nullable=False, default=True, server_default="true")
    # Is this rule live? Unlike `discovery_eligible` above, this one IS consulted on the matching
    # path — an inactive rule neither discovers nor qualifies, or "deactivation" would be
    # cosmetic. Owned by add_pack_deactivation.py.
    active = Column(Boolean, nullable=False, default=True, server_default="true")
    # Which pack lineage created this row. NULL means no pack ever claimed it — an analyst wrote
    # it, or it predates provenance — and a NULL row is NEVER eligible for pack deactivation.
    # Without this column "missing from the new pack" and "hand-authored" are the same
    # observation, and the first deactivation run would silently delete every analyst rule.
    owned_by_pack = Column(String(64), nullable=True)
    # Which pack run switched it off. `active=False AND deactivated_by_run IS NULL` means a HUMAN
    # disabled it, and no pack may quietly re-enable it — the same rule that stops
    # heal_internal_failures resurrecting a `paused` source.
    deactivated_by_run = Column(PGUUID(as_uuid=True), nullable=True)
    created_at = Column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class AlertTopic(Base):
    """A row in the Key-Intelligence-Topics catalogue (shared across feeds)."""

    __tablename__ = "alert_topics"

    id = Column(PGUUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    section = Column(String(128), nullable=False)
    label = Column(String(512), nullable=False)
    #: "What triggers an alert" — the agreed definition of the topic's scope, verbatim from the
    #: client tracker. It is what the criteria matcher is given at decision time: a bare label
    #: like "Supply chain updates" is far too loose for a model (or a person) to apply
    #: consistently, and this sentence is the thing the analyst and the client actually agreed.
    trigger = Column(Text, nullable=True)
    position = Column(Integer, nullable=False, default=0)
    is_custom = Column(Boolean, nullable=False, default=False)
    # Stable topic reference (P3 slug-pinning) — the merge key for alert_criteria cells
    # (topic_slug, group_no). Survives the catalogue's id churn so a checked cell can be templated
    # by slug instead of the volatile topic_id. Nullable column owned by
    # add_keyword_alert_slug_columns.py; pinned by seed_alert_topics.py.
    slug = Column(String(64), nullable=True)


class FeedAlertCriterion(Base):
    """A checked (topic, priority-band) cell for one feed.

    The matrix columns are High / Medium / Low. An alert fires when the cell at
    [the topic the AI read out of the article, the band the article inherited from its keyword
    row] is ticked — so the analyst subscribes to a topic *at a level of importance*, not to a
    topic outright.

    ``group_no`` is the previous column dimension (Competition Group 1-4) and is retained,
    nullable, only so pre-migration rows are not destroyed. Rows with ``band IS NULL`` are legacy
    and are ignored by ``alert_criteria.load_criteria``.
    """

    __tablename__ = "feed_alert_criteria"
    __table_args__ = (
        UniqueConstraint(
            "feed_key", "topic_id", "band", name="uq_feed_alert_criterion_band"
        ),
    )

    id = Column(PGUUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    feed_key = Column(String(32), nullable=False, index=True)
    topic_id = Column(
        PGUUID(as_uuid=True),
        ForeignKey("alert_topics.id", ondelete="CASCADE"),
        nullable=False,
    )
    band = Column(String(8), nullable=True)      # 'high' | 'medium' | 'low'
    group_no = Column(Integer, nullable=True)    # LEGACY competition category (1-4)


class FeedCompetitionGroup(Base):
    """A named Competition Group (the matrix columns) for a feed.

    The Alert-criteria matrix has 4 Competition Groups per feed. Each group holds
    a list of member company names. An article belongs to a group when one of its
    extracted companies matches; an auto-alert fires only when the article's
    ``(topic, group)`` cell is checked. ``name`` is just a human label.
    """

    __tablename__ = "feed_competition_groups"
    __table_args__ = (
        UniqueConstraint("feed_key", "group_no", name="uq_feed_competition_group"),
    )

    id = Column(PGUUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    feed_key = Column(String(32), nullable=False, index=True)
    group_no = Column(Integer, nullable=False)  # 1-4
    name = Column(String(128), nullable=True)
    companies = Column(ARRAY(String), nullable=False, default=list)
    updated_at = Column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=True,
    )


class FeedAlertFilter(Base):
    """The 'additional alert criteria' filter selections for one feed.

    ``filters`` is a dict of filter-name -> list[str] (empty list == 'All').
    """

    __tablename__ = "feed_alert_filters"

    id = Column(PGUUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    feed_key = Column(String(32), nullable=False, unique=True, index=True)
    filters = Column(JSONB, nullable=False, default=dict)
    updated_at = Column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=True,
    )

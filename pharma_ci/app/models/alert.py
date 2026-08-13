"""Alerting models — priority rule weights, alerts, review actions, email logs."""
from __future__ import annotations

import enum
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
from sqlalchemy import Enum as SQLEnum
from sqlalchemy.dialects.postgresql import ARRAY, UUID as PGUUID
from sqlalchemy.sql import func

from app.database import Base


class AlertType(str, enum.Enum):
    real_time = "real_time"
    newsletter = "newsletter"
    digest = "digest"


class AlertStatus(str, enum.Enum):
    pending_review = "pending_review"
    approved = "approved"
    rejected = "rejected"
    sent = "sent"
    failed = "failed"


class ReviewActionType(str, enum.Enum):
    approve = "approve"
    edit = "edit"
    reject = "reject"
    escalate = "escalate"


class EmailStatus(str, enum.Enum):
    sent = "sent"
    failed = "failed"
    bounced = "bounced"
    opened = "opened"
    clicked = "clicked"


class PriorityRuleWeight(Base):
    """Tunable weight for one rule in the hybrid priority score (rules YAML + LLM)."""

    __tablename__ = "priority_rule_weights"

    id = Column(PGUUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    rule_key = Column(String(100), nullable=False, unique=True)
    description = Column(String(512), nullable=True)
    weight = Column(Integer, nullable=True)
    is_active = Column(Boolean, nullable=False, default=True)
    version = Column(Integer, nullable=False, default=1)
    created_at = Column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    def __repr__(self) -> str:
        return (
            f"<PriorityRuleWeight rule_key={self.rule_key!r} weight={self.weight}>"
        )


class Alert(Base):
    """A generated alert awaiting human review before any send."""

    __tablename__ = "alerts"

    id = Column(PGUUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    # Nullable: rule-engine alerts (slice 3.2 — monitor hits, catalyst slips,
    # digests) have no source article. (The FK is dropped in the DB anyway —
    # articles is a TimescaleDB hypertable; see 0001_initial_schema.)
    article_id = Column(
        PGUUID(as_uuid=True),
        ForeignKey("articles.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    alert_type = Column(SQLEnum(AlertType, name="alert_type_enum"), nullable=True)
    subject = Column(Text, nullable=True)
    body_html = Column(Text, nullable=True)
    body_text = Column(Text, nullable=True)
    status = Column(
        SQLEnum(AlertStatus, name="alert_status_enum"),
        nullable=False,
        default=AlertStatus.pending_review,
        index=True,
    )
    confidence_threshold_passed = Column(Boolean, nullable=False, default=False)

    # ── Provenance. Without these an alert records no reason, and "show only the alerts my
    # checkboxes produced" is not expressible as a WHERE clause — which is why the feed's red
    # chip used to be a bare EXISTS that lit up for digests and workflow fan-outs alike.
    #: Who raised it: 'criteria' (the ticked [topic x band] cell), 'rule' (alert_rules engine),
    #: 'workflow', 'digest', 'manual'. NULL = written before provenance existed.
    origin = Column(String(16), nullable=True, index=True)
    #: The feed whose matrix fired. An article can sit in several feeds; only the one whose
    #: analyst ticked the cell should light up.
    feed_key = Column(String(32), nullable=True, index=True)
    #: Every ticked topic this article satisfied (one alert, all matched topics recorded).
    matched_topics = Column(ARRAY(String), nullable=True)
    #: The matcher's own sentence — the explain surface neither score ever had.
    match_reasoning = Column(Text, nullable=True)
    #: False when the full text could not be fetched and the verdict was reached on the headline
    #: alone. A headline-only call must be visible, never silent.
    body_available = Column(Boolean, nullable=True)

    approved_by = Column(
        PGUUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    approved_at = Column(DateTime(timezone=True), nullable=True)
    sent_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    def __repr__(self) -> str:
        return f"<Alert id={self.id} type={self.alert_type} status={self.status}>"


class AlertEvaluation(Base):
    """One (article, feed) decision by the post-landing alert pass — fired or not.

    Three jobs in one table:

    1. **Idempotency.** The old guard was a read-then-write EXISTS on ``alerts`` with no unique
       index behind it. It held only because it shared a transaction with the uniquely-constrained
       ``article_ai_analysis`` INSERT — an accident that disappears the moment the decision moves
       into its own task. The worker is configured ``task_acks_late`` with retries, so redelivery
       is routine, not hypothetical. The UNIQUE below is the real guard.
       It is scoped ``(article_id, feed_key)`` rather than put on ``alerts`` directly because
       ``workflows_runtime`` deliberately writes N alerts for one article, and a unique constraint
       there would break it.
    2. **The done-marker.** There is no "landed_at" and ``Article.updated_at`` cannot serve — the
       stranded sweep stamps it as a dispatch claim. This row is how the sweep knows not to
       re-evaluate.
    3. **The audit surface.** A `no` verdict is as interesting as a `yes`: it is the answer to
       "why didn't I get told about this", which is the question the matrix will actually be
       judged on.
    """

    __tablename__ = "alert_evaluations"
    __table_args__ = (
        UniqueConstraint("article_id", "feed_key", name="uq_alert_evaluation"),
    )

    id = Column(PGUUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    article_id = Column(PGUUID(as_uuid=True), nullable=False, index=True)
    feed_key = Column(String(32), nullable=False, index=True)
    #: True when a ticked cell matched and an Alert row was written.
    fired = Column(Boolean, nullable=False, default=False)
    matched_topics = Column(ARRAY(String), nullable=True)
    reasoning = Column(Text, nullable=True)
    band = Column(String(8), nullable=True)
    body_available = Column(Boolean, nullable=True)
    alert_id = Column(PGUUID(as_uuid=True), nullable=True)
    evaluated_at = Column(
        DateTime(timezone=True), server_default=func.now(), nullable=False, index=True
    )

    def __repr__(self) -> str:
        return (
            f"<AlertEvaluation article={self.article_id} feed={self.feed_key} "
            f"fired={self.fired}>"
        )


class ArticleAlertOutput(Base):
    """The CI Alert text generated on-demand for one article.

    Created by the Trigger Alert button on the article page. Holds the system
    template that produced it, the LLM body output, and optionally a
    humanization style applied on top. One row per article — re-triggering
    overwrites; humanizing transforms in place.
    """

    __tablename__ = "article_alert_outputs"

    id = Column(PGUUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    # No SQLAlchemy ForeignKey: `articles` is a TimescaleDB hypertable with a
    # composite primary key (id, scraped_at), so it cannot be a FK target.
    # Cleanup is handled by application-level deletion (or left to drift, the
    # same as ArticleAIAnalysis / ArticleEntity do).
    article_id = Column(
        PGUUID(as_uuid=True), nullable=False, unique=True, index=True,
    )
    # The template id (from frontmatter) that produced the current body.
    template_id = Column(String(64), nullable=False)
    template_label = Column(String(128), nullable=True)
    # When the alert was produced by a Claude-style skill (skills/<id>/) rather
    # than a TEMPLATES/*.md category template, the skill id and the branded
    # .docx it rendered. ``docx_object_key`` is the ``s3://bucket/key`` path in
    # MinIO; ``docx_filename`` is the friendly name for the download.
    skill_id = Column(String(64), nullable=True)
    docx_object_key = Column(String(512), nullable=True)
    docx_filename = Column(String(256), nullable=True)
    # The .pdf half of the same deliverable (LibreOffice-rendered from the .docx by
    # the skill's own builder). Nullable and independent of the .docx columns: a
    # skill whose PDF conversion failed still has a perfectly good .docx.
    pdf_object_key = Column(String(512), nullable=True)
    pdf_filename = Column(String(256), nullable=True)
    # The humanization template id applied on top of the base body, if any.
    humanization_id = Column(String(64), nullable=True)
    humanization_label = Column(String(128), nullable=True)
    # The current alert text the user sees in Open Output.
    content = Column(Text, nullable=False, default="")
    # The pre-humanization body, kept so re-humanizing re-applies on the
    # original alert rather than re-humanizing already-humanized text.
    base_content = Column(Text, nullable=True)
    matched_company = Column(String(256), nullable=True)
    model_version = Column(String(100), nullable=True)
    tokens_used = Column(Integer, nullable=True)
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
        return (
            f"<ArticleAlertOutput id={self.id} article_id={self.article_id} "
            f"template={self.template_id}>"
        )


class ReviewAction(Base):
    """An action taken by a reviewer on an article / alert in the review queue."""

    __tablename__ = "review_actions"

    id = Column(PGUUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    # Nullable: actions on rule-engine alerts (slice 3.2) have no article.
    article_id = Column(
        PGUUID(as_uuid=True),
        ForeignKey("articles.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    alert_id = Column(
        PGUUID(as_uuid=True),
        ForeignKey("alerts.id", ondelete="SET NULL"),
        nullable=True,
    )
    user_id = Column(
        PGUUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )
    action = Column(
        SQLEnum(ReviewActionType, name="review_action_type_enum"), nullable=True
    )
    notes = Column(Text, nullable=True)
    created_at = Column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    def __repr__(self) -> str:
        return f"<ReviewAction id={self.id} action={self.action} user={self.user_id}>"


class EmailLog(Base):
    """Delivery + engagement record for an alert email."""

    __tablename__ = "email_logs"

    id = Column(PGUUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    alert_id = Column(
        PGUUID(as_uuid=True),
        ForeignKey("alerts.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    recipient = Column(String(512), nullable=True)
    status = Column(SQLEnum(EmailStatus, name="email_status_enum"), nullable=True)
    error_message = Column(Text, nullable=True)
    opens = Column(Integer, nullable=False, default=0)
    clicks = Column(Integer, nullable=False, default=0)
    sent_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    def __repr__(self) -> str:
        return (
            f"<EmailLog id={self.id} recipient={self.recipient!r} "
            f"status={self.status}>"
        )

"""Human review queue API — the gate every alert passes before it can be sent.

No alert is ever auto-sent: alerts land in ``pending_review`` and a reviewer
must approve, reject, edit or escalate them here. Every decision is recorded
as a ReviewAction for the audit trail.
"""
from __future__ import annotations

from app import feature_flags

import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.database import get_db
from app.dependencies import require_permission, require_section
from app.entitlements import ALL, get_visible_indications, require_article_visible
from app.email_sender import send_email, smtp_configured, text_to_html, wrap_html
from app.scope_gateway import scope_clause
from app.slack_sender import send_slack, slack_configured
from app.models.alert import (
    Alert,
    AlertStatus,
    AlertType,
    ArticleAlertOutput,
    EmailLog,
    EmailStatus,
    ReviewAction,
    ReviewActionType,
)
from app.models.article import Article
from app.models.enrichment import ArticleAIAnalysis
from app.models.feed_config import FeedRecipient
from app.models.user import User, UserRole
from app.models.user_indication_assignment import UserIndicationAssignment
from app.schemas.alert import (
    AlertRead,
    ReviewActionCreate,
    ReviewActionResult,
    ReviewQueueItem,
    ReviewQueueList,
)

router = APIRouter(prefix="/review", tags=["review"], dependencies=[Depends(require_section("pipeline"))])

# Fallback reviewer used when an action arrives without an explicit user_id.
_DEFAULT_REVIEWER_EMAIL = "reviewer@pharma-ci.local"


def _alert_feed_key(db: Session, alert: Alert) -> str | None:
    """The feed_key a per-article alert targets (None for a digest = all feeds)."""
    article = db.execute(
        select(Article).where(Article.id == alert.article_id)
    ).scalar_one_or_none()
    return article.feed_key if article else None


def _assignment_recipients(db: Session, alert: Alert) -> tuple[list[str], list[str]]:
    """P3-C1: ``(to, bcc)`` derived from user_indication_assignment (role='recipient', channel
    to|bcc) joined to users — the scale-out, user-keyed recipient source. Digest = every indication;
    per-article = the article's indication only. Returns ``([], [])`` when the table is empty."""
    q = (
        select(User.email, UserIndicationAssignment.channel)
        .join(User, User.id == UserIndicationAssignment.user_id)
        .where(
            UserIndicationAssignment.role == "recipient",
            UserIndicationAssignment.channel.in_(("to", "bcc")),
        )
    )
    if alert.alert_type != AlertType.digest:
        feed_key = _alert_feed_key(db, alert)
        if not feed_key:
            return [], []
        q = q.where(UserIndicationAssignment.indication == feed_key)
    rows = db.execute(q).all()
    to = sorted({email for email, ch in rows if ch == "to"})
    bcc = sorted({email for email, ch in rows if ch == "bcc"})
    return to, bcc


def _recipients_for_alert(db: Session, alert: Alert) -> tuple[list[str], list[str]]:
    """Resolve an alert's recipients into ``(to, bcc)`` email lists.

    A ``digest`` alert spans every feed, so it goes to all recipients;
    a per-article alert goes to the recipients of the article's feed only.
    ``hidden`` recipients are returned as BCC.

    P3-C1: when RECIPIENTS_FROM_ASSIGNMENTS, the user_indication_assignment recipients are UNIONed
    in ADDITIVELY — external (non-user) feed_recipients emails are never dropped; with the assignment
    table empty this is a no-op (zero-diff).
    """
    from app.config import settings

    if alert.alert_type == AlertType.digest:
        rows = db.execute(select(FeedRecipient)).scalars().all()
    else:
        feed_key = _alert_feed_key(db, alert)
        rows = (
            db.execute(
                select(FeedRecipient).where(FeedRecipient.feed_key == feed_key)
            ).scalars().all()
            if feed_key
            else []
        )
    to = {r.email for r in rows if not r.hidden}
    bcc = {r.email for r in rows if r.hidden}

    if feature_flags.flag('recipients_from_assignments'):
        a_to, a_bcc = _assignment_recipients(db, alert)
        to |= set(a_to)
        bcc |= set(a_bcc)

    return sorted(to), sorted(bcc)


def _docx_attachment(db: Session, alert: Alert) -> list[tuple[str, bytes, str]]:
    """Return the branded ``.docx`` (if any) for this alert's article as an
    email attachment list. Best-effort — never raises."""
    if alert.article_id is None:
        return []
    row = db.execute(
        select(ArticleAlertOutput).where(
            ArticleAlertOutput.article_id == alert.article_id
        )
    ).scalar_one_or_none()
    if row is None or not row.docx_object_key:
        return []
    try:
        from storage.s3_client import S3Client

        data = S3Client().download_bytes(row.docx_object_key)
    except Exception:  # noqa: BLE001
        return []
    filename = row.docx_filename or f"{row.skill_id or 'ci-alert'}.docx"
    return [(
        filename, data,
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    )]


def _deliver_alert(db: Session, alert: Alert) -> str:
    """Deliver an approved alert over every configured channel (email + Slack).

    Email goes to the feed's recipients (one ``EmailLog`` per recipient); Slack
    posts to the configured Incoming Webhook. The two channels are independent —
    one can succeed while the other is off or fails. ``alert.status`` becomes
    ``sent`` if any channel delivered, ``failed`` if all configured channels
    failed. Never raises — delivery problems must not roll back the approval.
    """
    subject = alert.subject or "CI Scientists Alert"
    text_body = alert.body_text or ""
    html_body = alert.body_html or wrap_html(subject, text_to_html(text_body))
    now = datetime.now(timezone.utc)

    parts: list[str] = []
    any_sent = False
    any_failed = False

    # ── Email ──────────────────────────────────────────────────────────────
    if smtp_configured():
        to, bcc = _recipients_for_alert(db, alert)
        if to or bcc:
            attachments = _docx_attachment(db, alert)
            ok, err = send_email(
                subject, html_body, text_body, to, bcc, attachments=attachments,
            )
            for addr in (to + bcc):
                db.add(EmailLog(
                    alert_id=alert.id, recipient=addr,
                    status=EmailStatus.sent if ok else EmailStatus.failed,
                    error_message=None if ok else (err or "")[:1000],
                    sent_at=now if ok else None,
                ))
            if ok:
                any_sent = True
                parts.append(f"emailed {len(to) + len(bcc)} recipient(s)")
            else:
                any_failed = True
                parts.append(f"email failed ({err})")
        else:
            parts.append("no email recipients for this feed")
    else:
        parts.append("SMTP not configured")

    # ── Slack ──────────────────────────────────────────────────────────────
    if slack_configured():
        priority = None
        url = None
        if alert.article_id is not None:
            article = db.execute(
                select(Article).where(Article.id == alert.article_id)
            ).scalar_one_or_none()
            url = article.url if article else None
            analysis = db.execute(
                select(ArticleAIAnalysis).where(
                    ArticleAIAnalysis.article_id == alert.article_id
                )
            ).scalar_one_or_none()
            if analysis and analysis.priority:
                priority = analysis.priority.value
        ok, err = send_slack(subject, text_body[:1800], url=url, priority=priority)
        if ok:
            any_sent = True
            parts.append("posted to Slack")
        else:
            any_failed = True
            parts.append(f"Slack failed ({err})")

    if any_sent:
        alert.status = AlertStatus.sent
        alert.sent_at = now
    elif any_failed:
        alert.status = AlertStatus.failed

    return "Approved — " + ("; ".join(parts) or "no delivery channel configured") + "."


def _get_or_create_default_reviewer(db: Session) -> User:
    """Return the default reviewer user, creating it on first use."""
    user = db.execute(
        select(User).where(User.email == _DEFAULT_REVIEWER_EMAIL)
    ).scalar_one_or_none()
    if user is None:
        user = User(
            email=_DEFAULT_REVIEWER_EMAIL,
            name="Default Reviewer",
            role=UserRole.reviewer,
        )
        db.add(user)
        db.flush()
    return user


@router.post(
    "/test-delivery",
    dependencies=[Depends(require_permission("config.recipients"))],
)
def test_delivery(
    to: str | None = Query(
        default=None, description="Email to send the test to (default: SMTP_FROM)"
    ),
) -> dict:
    """Send a test alert over every configured channel to verify delivery setup.

    Use this to confirm SMTP / Slack work before relying on the approve flow.
    Email defaults to the configured ``SMTP_FROM`` address (a safe self-test).
    """
    from app.email_sender import _from_address

    subject = "CI Scientists — delivery test"
    text = (
        "This is a test alert from CI Scientists. If you received it, "
        "alert delivery is working."
    )
    result: dict = {
        "smtp_configured": smtp_configured(),
        "slack_configured": slack_configured(),
    }

    if smtp_configured():
        addr = (to or _from_address()).strip()
        ok, err = send_email(
            subject, wrap_html(subject, text_to_html(text)), text,
            [addr] if addr else [],
        )
        result["email"] = {"ok": ok, "detail": f"sent to {addr}" if ok else err}
    else:
        result["email"] = {"ok": False, "detail": "SMTP not configured"}

    if slack_configured():
        ok, err = send_slack(subject, text, priority="low")
        result["slack"] = {"ok": ok, "detail": "posted" if ok else err}
    else:
        result["slack"] = {"ok": False, "detail": "Slack not configured"}

    return result


@router.get("/queue", response_model=ReviewQueueList)
def review_queue(
    db: Session = Depends(get_db),
    visible=Depends(get_visible_indications),
    indication: str | None = Query(
        default=None,
        description="Filter to one indication the AI tagged (a registry key)",
    ),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
) -> ReviewQueueList:
    """Return alerts awaiting review, enriched with their article context.

    Pass ``indication`` to return only the alerts whose article the AI tagged
    for that indication — this powers the per-indication review sections.

    Tenant-scoped (mechanism #1): article-backed alerts are filtered to those whose
    analysis content_indications overlaps ``visible``; article-less rule-engine alerts
    pass through (they have no indication column). No-op for ALL.
    """
    conditions = [Alert.status == AlertStatus.pending_review]
    if indication:
        conditions.append(ArticleAIAnalysis.indications.any(indication))
    art_clause = scope_clause("ArticleAIAnalysis", visible)
    if art_clause is not None:
        conditions.append(
            or_(
                Alert.article_id.is_(None),
                Alert.article_id.in_(
                    select(ArticleAIAnalysis.article_id).where(art_clause)
                ),
            )
        )

    # Outer joins: rule-engine alerts (slice 3.2) have no article — they must
    # still surface in the review queue (the item builder below handles None).
    base = (
        select(Alert, Article, ArticleAIAnalysis)
        .outerjoin(Article, Alert.article_id == Article.id)
        .outerjoin(ArticleAIAnalysis, ArticleAIAnalysis.article_id == Article.id)
        .where(*conditions)
    )

    total = db.execute(
        select(func.count())
        .select_from(Alert)
        .outerjoin(Article, Alert.article_id == Article.id)
        .outerjoin(ArticleAIAnalysis, ArticleAIAnalysis.article_id == Article.id)
        .where(*conditions)
    ).scalar_one()

    rows = db.execute(
        base.order_by(Alert.created_at.desc()).limit(limit).offset(offset)
    ).all()

    # Which of these articles have a skill-rendered .docx ready to download.
    article_ids = [a.article_id for a, _, _ in rows if a.article_id is not None]
    docx_by_article: dict = {}
    if article_ids:
        for out in db.execute(
            select(ArticleAlertOutput).where(
                ArticleAlertOutput.article_id.in_(article_ids)
            )
        ).scalars().all():
            docx_by_article[out.article_id] = out

    items: list[ReviewQueueItem] = []
    for alert, article, analysis in rows:
        out = docx_by_article.get(alert.article_id)
        items.append(
            ReviewQueueItem(
                alert=AlertRead.model_validate(alert),
                article_title=article.title if article else None,
                article_url=article.url if article else None,
                article_published_at=article.published_at if article else None,
                indications=(
                    [i for i in (analysis.indications or []) if visible is ALL or i in visible]
                    if analysis else None
                ),
                priority=analysis.priority if analysis else None,
                priority_score=analysis.priority_score if analysis else None,
                summary=analysis.summary if analysis else None,
                competitive_implications=(
                    analysis.competitive_implications if analysis else None
                ),
                recommended_action=(
                    analysis.recommended_action if analysis else None
                ),
                skill_id=out.skill_id if out else None,
                has_docx=bool(out and out.docx_object_key),
            )
        )

    return ReviewQueueList(total=total, limit=limit, offset=offset, items=items)


@router.post(
    "/{alert_id}/action",
    response_model=ReviewActionResult,
    dependencies=[Depends(require_permission("content.review"))],
)
def submit_review_action(
    alert_id: uuid.UUID,
    payload: ReviewActionCreate,
    db: Session = Depends(get_db),
    visible=Depends(get_visible_indications),
) -> ReviewActionResult:
    """Record a reviewer decision on an alert and update its status.

    Requires ``content.review``: approving runs the delivery path, so this endpoint can
    put edited, client-facing copy in a customer's inbox. It previously required only a
    valid login. Admins pass implicitly; grant the key to whoever works the queue.

    approve   -> alert becomes ``approved`` (ready for the send pipeline)
    reject    -> alert becomes ``rejected``
    edit      -> subject/body updated, alert stays ``pending_review``
    escalate  -> alert stays ``pending_review`` (flagged for a senior reviewer)

    Tenant-scoped (mechanism #1): a reviewer may only act on an article-backed alert
    whose analysis content_indications overlaps their entitlement (404 otherwise);
    article-less rule-engine alerts are not article-scoped. No-op for ALL.
    """
    alert = db.get(Alert, alert_id)
    if alert is None:
        raise HTTPException(status_code=404, detail="Alert not found")
    if alert.article_id is not None:
        require_article_visible(db, alert.article_id, visible)

    # Resolve the acting user.
    if payload.user_id is not None:
        user = db.get(User, payload.user_id)
        if user is None:
            raise HTTPException(status_code=404, detail="User not found")
    else:
        user = _get_or_create_default_reviewer(db)

    now = datetime.now(timezone.utc)
    email_detail: str | None = None

    if payload.action == ReviewActionType.approve:
        alert.status = AlertStatus.approved
        alert.approved_by = user.id
        alert.approved_at = now
        # Approval is the send trigger — deliver to the feed's recipients.
        # _deliver_alert may further move status to sent / failed.
        email_detail = _deliver_alert(db, alert)
    elif payload.action == ReviewActionType.reject:
        alert.status = AlertStatus.rejected
    elif payload.action == ReviewActionType.edit:
        if payload.edited_subject is not None:
            alert.subject = payload.edited_subject
        if payload.edited_body is not None:
            alert.body_text = payload.edited_body
        # An edited alert remains in the queue for a final approve.
    # escalate leaves the alert pending_review.

    review_action = ReviewAction(
        article_id=alert.article_id,
        alert_id=alert.id,
        user_id=user.id,
        action=payload.action,
        notes=payload.notes,
    )
    db.add(review_action)
    db.commit()
    db.refresh(review_action)

    return ReviewActionResult(
        alert_id=alert.id,
        action=payload.action,
        new_alert_status=alert.status,
        review_action_id=review_action.id,
        email_detail=email_detail,
    )

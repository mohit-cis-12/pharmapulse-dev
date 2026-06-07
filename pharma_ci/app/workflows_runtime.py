"""Workflow execution engine — selects articles for a workflow's scope, builds
the digest, and delivers it (review-first or auto-send).

This is the single digest engine for the platform: the legacy 07:00 newsletter
is now just a seeded ``Workflow`` that runs through here, and the scheduler
(``workers.workflow_tasks``) calls :func:`run_workflow` for every due workflow.
"""
from __future__ import annotations

import html as _html
import logging
from datetime import date, datetime, timezone, timedelta

from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Session

from app.email_sender import send_email, wrap_html
from app.models.alert import Alert, AlertStatus, AlertType
from app.models.article import Article, ArticleEntity, ArticleStatus, EntityType
from app.models.enrichment import ArticleAIAnalysis, Priority
from app.models.intelligence import Catalyst, Signal
from app.models.user import EntityFollow
from app.models.workflow import Workflow, WorkflowRun
from app.slack_sender import send_slack

logger = logging.getLogger(__name__)

# Digest sections — (title, set of event_type values). Anything whose
# event_type isn't listed falls into the fallback section.
DIGEST_SECTIONS: list[tuple[str, set[str]]] = [
    ("Regulatory Updates", {"regulatory_approval", "regulatory_action", "safety_signal"}),
    ("Clinical Trial Updates", {"clinical_readout", "trial_update"}),
    ("Competitor Moves", {"ma_licensing", "pipeline_update"}),
    ("Market Access & Commercial", {"commercial_launch"}),
]
DIGEST_FALLBACK_SECTION = "Other Watchlist Items"

# Priority bands, low → high. min_priority filters to "this band and above".
_PRIORITY_ORDER = ["low", "medium", "high"]


def _now() -> datetime:
    return datetime.now(timezone.utc)


def select_articles(db: Session, scope: dict, owner_user_id=None) -> list:
    """Return ``[(Article, ArticleAIAnalysis|None), …]`` matching the scope.

    scope keys (all optional): ``window_hours`` (default 24), ``min_priority``
    ('any'|'low'|'medium'|'high'), ``event_types`` (list), ``indications`` (list),
    ``watchlist`` (bool — restrict to the owner's followed entities).
    With no filters this reproduces the original "all processed in the last 24h".
    """
    scope = scope or {}
    window_hours = int(scope.get("window_hours") or 24)
    cutoff = _now() - timedelta(hours=window_hours)

    stmt = (
        select(Article, ArticleAIAnalysis)
        .outerjoin(ArticleAIAnalysis, ArticleAIAnalysis.article_id == Article.id)
        .where(
            Article.status == ArticleStatus.processed,
            Article.created_at >= cutoff,
        )
        .order_by(Article.created_at.desc())
    )

    min_priority = (scope.get("min_priority") or "any").lower()
    if min_priority in _PRIORITY_ORDER:
        allowed = _PRIORITY_ORDER[_PRIORITY_ORDER.index(min_priority):]
        stmt = stmt.where(ArticleAIAnalysis.priority.in_([Priority(p) for p in allowed]))

    event_types = [e for e in (scope.get("event_types") or []) if e]
    if event_types:
        stmt = stmt.where(ArticleAIAnalysis.event_type.in_(event_types))

    indications = [i for i in (scope.get("indications") or []) if i]
    if indications:
        # Postgres array overlap (&&) — article tagged with any requested indication.
        stmt = stmt.where(ArticleAIAnalysis.indications.overlap(indications))

    # Personalization: restrict to the workflow owner's followed entities.
    if scope.get("watchlist") and owner_user_id is not None:
        follows = (
            db.query(EntityFollow).filter(EntityFollow.user_id == owner_user_id).all()
        )
        conds = []
        for f in follows:
            try:
                conds.append(
                    and_(
                        ArticleEntity.entity_type == EntityType(f.entity_type),
                        ArticleEntity.normalized_value == f.entity_value,
                    )
                )
            except ValueError:
                continue
        if not conds:
            return []  # owner follows nothing → nothing to digest
        art_ids = select(ArticleEntity.article_id).where(or_(*conds)).distinct().subquery()
        stmt = stmt.where(Article.id.in_(select(art_ids.c.article_id)))

    return db.execute(stmt).all()


def build_digest(rows: list, title: str) -> tuple[str, str, str]:
    """Bucket rows into sections and render ``(subject, html, text)``."""
    buckets: dict[str, list] = {}
    for article, analysis in rows:
        event_type = (analysis.event_type if analysis else None) or "other"
        section = DIGEST_FALLBACK_SECTION
        for name, types in DIGEST_SECTIONS:
            if event_type in types:
                section = name
                break
        buckets.setdefault(section, []).append((article, analysis))

    section_order = [name for name, _ in DIGEST_SECTIONS] + [DIGEST_FALLBACK_SECTION]

    html_parts: list[str] = []
    text_parts: list[str] = []
    for name in section_order:
        items = buckets.get(name)
        if not items:
            continue
        html_parts.append(
            f'<h2 style="margin:22px 0 8px;font-size:14px;color:#0f766e;'
            f'border-bottom:1px solid #e2e8f0;padding-bottom:4px;">'
            f"{_html.escape(name)} ({len(items)})</h2>"
        )
        text_parts.append(f"\n{name} ({len(items)})")
        for article, analysis in items:
            t = _html.escape(article.title or "(untitled)")
            url = _html.escape(article.url or "#")
            summary = _html.escape(((analysis.summary if analysis else None) or "")[:240])
            html_parts.append(
                f'<p style="margin:0 0 12px;line-height:1.5;">'
                f'<a href="{url}" style="color:#0f172a;font-weight:600;'
                f'text-decoration:none;">{t}</a>'
                + (
                    f'<br><span style="color:#64748b;font-size:13px;">{summary}</span>'
                    if summary
                    else ""
                )
                + "</p>"
            )
            text_parts.append(f"- {article.title}\n  {article.url}")

    today = _now().date()
    subject = f"{title} — {len(rows)} items ({today})"
    body_html = wrap_html(f"{title} — {today}", "".join(html_parts))
    body_text = "\n".join(text_parts).strip()
    return subject, body_html, body_text


def build_intel_digest(db: Session, scope: dict, title: str) -> tuple[str, str, str, int, list]:
    """Build the "what changed / what's coming" digest (Plan.txt A12).

    Pulls recent **signals** (the change feed) and upcoming **catalysts** (the
    calendar) instead of articles, so the weekly brief answers the two questions
    a news digest can't. Returns ``(subject, html, text, count, signals)``.
    """
    scope = scope or {}
    window_hours = int(scope.get("window_hours") or 168)  # default 7 days
    cutoff = _now() - timedelta(hours=window_hours)
    indications = [i.upper() for i in (scope.get("indications") or []) if i]

    sig_q = select(Signal).where(Signal.detected_at >= cutoff)
    if indications:
        sig_q = sig_q.where(Signal.indication.in_(indications))
    signals = list(
        db.execute(sig_q.order_by(Signal.score.desc(), Signal.detected_at.desc()).limit(25)).scalars()
    )

    cat_q = select(Catalyst).where(Catalyst.event_date >= date.today())
    if indications:
        cat_q = cat_q.where(Catalyst.indication.in_(indications))
    catalysts = list(db.execute(cat_q.order_by(Catalyst.event_date.asc()).limit(25)).scalars())

    html_parts: list[str] = []
    text_parts: list[str] = []

    if signals:
        html_parts.append(
            '<h2 style="margin:22px 0 8px;font-size:14px;color:#0f766e;'
            'border-bottom:1px solid #e2e8f0;padding-bottom:4px;">'
            f"What changed ({len(signals)})</h2>"
        )
        text_parts.append(f"\nWHAT CHANGED ({len(signals)})")
        for s in signals:
            t = _html.escape(s.title or "")
            why = _html.escape(s.why or "")
            html_parts.append(
                f'<p style="margin:0 0 10px;line-height:1.5;"><b>{t}</b>'
                + (f'<br><span style="color:#64748b;font-size:13px;">{why}</span>' if why else "")
                + "</p>"
            )
            text_parts.append(f"- {s.title}" + (f"\n  {s.why}" if s.why else ""))

    if catalysts:
        html_parts.append(
            '<h2 style="margin:22px 0 8px;font-size:14px;color:#0f766e;'
            'border-bottom:1px solid #e2e8f0;padding-bottom:4px;">'
            f"What's coming ({len(catalysts)})</h2>"
        )
        text_parts.append(f"\nWHAT'S COMING ({len(catalysts)})")
        for c in catalysts:
            when = c.event_date.strftime("%b %Y") if c.event_date else ""
            label = _html.escape(f"{when} — {c.title}")
            html_parts.append(
                f'<p style="margin:0 0 8px;line-height:1.5;"><span style="color:#0f766e;'
                f'font-weight:600;">{_html.escape(when)}</span> &nbsp;{_html.escape(c.title or "")}</p>'
            )
            text_parts.append(f"- {label}")

    count = len(signals) + len(catalysts)
    today = _now().date()
    subject = f"{title} — {len(signals)} changes, {len(catalysts)} upcoming ({today})"
    body_html = wrap_html(f"{title} — {today}", "".join(html_parts))
    body_text = "\n".join(text_parts).strip()
    return subject, body_html, body_text, count, signals


def _run_intel_digest(db: Session, wf: Workflow) -> WorkflowRun:
    """Execute an ``action='intel_digest'`` workflow (signals + catalysts)."""
    now = _now()
    subject, body_html, body_text, count, signals = build_intel_digest(
        db, wf.scope or {}, wf.name or "CI Intelligence Digest"
    )

    # The Alert FK requires an article — anchor to a signal's source article, else
    # the most recent article in the corpus.
    article_id = next((s.article_id for s in signals if s.article_id), None)
    if article_id is None:
        article_id = db.execute(
            select(Article.id).order_by(Article.created_at.desc()).limit(1)
        ).scalars().first()

    if count == 0 or article_id is None:
        run = WorkflowRun(
            workflow_id=wf.id, run_at=now, status="empty", item_count=count,
            detail="No signals/catalysts in window." if count == 0 else "No article to anchor alert.",
        )
        db.add(run)
        wf.last_run_at = now
        db.commit()
        db.refresh(run)
        return run

    alert = Alert(
        article_id=article_id, alert_type=AlertType.digest, subject=subject,
        body_html=body_html, body_text=body_text, status=AlertStatus.pending_review,
    )
    delivery = wf.delivery or {}
    mode = (delivery.get("mode") or "review").lower()
    status, detail = "ok", "Queued for review."
    if mode == "auto_send":
        recipients = [r for r in (delivery.get("email_recipients") or []) if r]
        sent_any, bits = False, []
        if recipients:
            ok, err = send_email(subject, body_html, body_text, recipients)
            sent_any = sent_any or ok
            bits.append("email:ok" if ok else f"email:{err}")
        if delivery.get("slack"):
            ok, err = send_slack(subject, body_text[:2900])
            sent_any = sent_any or ok
            bits.append("slack:ok" if ok else f"slack:{err}")
        if sent_any:
            alert.status, alert.sent_at, detail = AlertStatus.sent, now, "; ".join(bits)
        else:
            status, detail = "error", "; ".join(bits) or "auto_send: no channel"
    db.add(alert)
    db.commit()
    db.refresh(alert)

    run = WorkflowRun(
        workflow_id=wf.id, run_at=now, status=status, item_count=count,
        alert_id=alert.id, detail=detail[:500],
    )
    db.add(run)
    wf.last_run_at = now
    db.commit()
    db.refresh(run)
    return run


def run_workflow(db: Session, wf: Workflow) -> WorkflowRun:
    """Execute one workflow: select → build digest → deliver. Records a run."""
    if (wf.action or "digest") == "intel_digest":
        return _run_intel_digest(db, wf)

    now = _now()
    rows = select_articles(db, wf.scope or {}, wf.owner_user_id)

    if not rows:
        run = WorkflowRun(
            workflow_id=wf.id, run_at=now, status="empty", item_count=0,
            detail="No matching items in window.",
        )
        db.add(run)
        wf.last_run_at = now
        db.commit()
        db.refresh(run)
        logger.info("Workflow %s: nothing to send", wf.id)
        return run

    subject, body_html, body_text = build_digest(rows, wf.name or "CI Digest")
    delivery = wf.delivery or {}
    mode = (delivery.get("mode") or "review").lower()

    alert = Alert(
        article_id=rows[0][0].id,
        alert_type=AlertType.digest,
        subject=subject,
        body_html=body_html,
        body_text=body_text,
        status=AlertStatus.pending_review,
    )

    status = "ok"
    detail = "Queued for review."
    if mode == "auto_send":
        recipients = [r for r in (delivery.get("email_recipients") or []) if r]
        sent_any = False
        bits: list[str] = []
        if recipients:
            ok, err = send_email(subject, body_html, body_text, recipients)
            sent_any = sent_any or ok
            bits.append("email:ok" if ok else f"email:{err}")
        if delivery.get("slack"):
            ok, err = send_slack(subject, body_text[:2900])
            sent_any = sent_any or ok
            bits.append("slack:ok" if ok else f"slack:{err}")
        if sent_any:
            alert.status = AlertStatus.sent
            alert.sent_at = now
            detail = "; ".join(bits)
        else:
            # Nothing delivered — keep it in the review queue as a safe fallback.
            status = "error"
            detail = "; ".join(bits) or "auto_send: no email/Slack configured"

    db.add(alert)
    db.commit()
    db.refresh(alert)

    run = WorkflowRun(
        workflow_id=wf.id, run_at=now, status=status, item_count=len(rows),
        alert_id=alert.id, detail=detail[:500],
    )
    db.add(run)
    wf.last_run_at = now
    db.commit()
    db.refresh(run)
    logger.info("Workflow %s: %d items, mode=%s, status=%s", wf.id, len(rows), mode, status)
    return run


# ── Event-triggered workflows ─────────────────────────────────────────────────

_PRIORITY_RANK = {"low": 1, "medium": 2, "high": 3}


def _article_matches(db: Session, article: Article, analysis, wf: Workflow) -> bool:
    """True if a freshly-enriched article matches an event workflow's scope."""
    if analysis is None:
        return False
    scope = wf.scope or {}

    mp = (scope.get("min_priority") or "any").lower()
    if mp in _PRIORITY_RANK:
        pr = analysis.priority.value if isinstance(analysis.priority, Priority) else None
        if not pr or _PRIORITY_RANK.get(pr, 0) < _PRIORITY_RANK[mp]:
            return False

    ets = [e for e in (scope.get("event_types") or []) if e]
    if ets and (analysis.event_type or "") not in ets:
        return False

    inds = [i for i in (scope.get("indications") or []) if i]
    if inds and not (set(analysis.indications or []) & set(inds)):
        return False

    if scope.get("watchlist") and wf.owner_user_id is not None:
        follows = db.query(EntityFollow).filter(EntityFollow.user_id == wf.owner_user_id).all()
        if not follows:
            return False
        wanted = {(f.entity_type, f.entity_value) for f in follows}
        ents = db.execute(
            select(ArticleEntity.entity_type, ArticleEntity.normalized_value)
            .where(ArticleEntity.article_id == article.id)
        ).all()
        have = {
            (et.value if isinstance(et, EntityType) else str(et), v) for et, v in ents
        }
        if not (wanted & have):
            return False

    return True


def fire_event_workflows(db: Session, article_id) -> int:
    """Run any enabled event workflow whose scope matches this article.

    Called once per article after enrichment. Each match produces a single-item
    real-time alert delivered per the workflow's delivery (review or auto_send).
    """
    article = db.execute(select(Article).where(Article.id == article_id)).scalars().first()
    if article is None:
        return 0
    analysis = db.execute(
        select(ArticleAIAnalysis).where(ArticleAIAnalysis.article_id == article_id)
    ).scalars().first()

    workflows = (
        db.query(Workflow)
        .filter(Workflow.enabled.is_(True), Workflow.trigger_type == "event")
        .all()
    )
    fired = 0
    for wf in workflows:
        if not _article_matches(db, article, analysis, wf):
            continue
        now = _now()
        subject, body_html, body_text = build_digest([(article, analysis)], wf.name or "CI alert")
        delivery = wf.delivery or {}
        mode = (delivery.get("mode") or "review").lower()
        alert = Alert(
            article_id=article.id, alert_type=AlertType.real_time,
            subject=subject, body_html=body_html, body_text=body_text,
            status=AlertStatus.pending_review,
        )
        status, detail = "ok", "Queued for review."
        if mode == "auto_send":
            recipients = [r for r in (delivery.get("email_recipients") or []) if r]
            sent_any, bits = False, []
            if recipients:
                ok, err = send_email(subject, body_html, body_text, recipients)
                sent_any = sent_any or ok
                bits.append("email:ok" if ok else f"email:{err}")
            if delivery.get("slack"):
                ok, err = send_slack(subject, body_text[:2900])
                sent_any = sent_any or ok
                bits.append("slack:ok" if ok else f"slack:{err}")
            if sent_any:
                alert.status, alert.sent_at, detail = AlertStatus.sent, now, "; ".join(bits)
            else:
                status, detail = "error", "; ".join(bits) or "auto_send: no channel"
        db.add(alert)
        db.commit()
        db.refresh(alert)
        db.add(WorkflowRun(
            workflow_id=wf.id, run_at=now, status=status, item_count=1,
            alert_id=alert.id, detail=detail[:500],
        ))
        wf.last_run_at = now
        db.commit()
        fired += 1
    if fired:
        logger.info("fire_event_workflows: article %s fired %d workflow(s)", article_id, fired)
    return fired

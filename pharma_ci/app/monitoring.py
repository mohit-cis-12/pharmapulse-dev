"""Source-health monitoring — classify sources, alert on breakages.

A source is *unhealthy* when it is failing or has gone stale:
* ``failed``   — status == failed.
* ``degraded`` — status == degraded, or consecutive_failures >= threshold.
* ``stale``    — active but no successful crawl in ``health_stale_hours`` (and
                 old enough to judge).

``run_health_check`` alerts only on **transitions** — a source is reported once
when it first breaks (``health_notified_at`` set) and the flag is cleared when
it recovers — so the hourly monitor never spams the same breakage.
"""
from __future__ import annotations

import html as _html
import logging
from collections import Counter
from datetime import datetime, timedelta, timezone

from sqlalchemy.orm import Session

from app.config import settings
from app.email_sender import send_email, wrap_html
from app.models.source import Source, SourceStatus
from app.slack_sender import send_slack

logger = logging.getLogger(__name__)

UNHEALTHY = {"failed", "degraded", "stale"}
# A source that crawls "successfully" (no error, links found) but only ever
# yields boilerplate — many articles ingested, ZERO ever reaching `processed`
# (every one filtered_out as nav/CTA junk). This is the silent failure mode of a
# generic scrape against a JS-rendered listing page (it scrapes its own menu).
# Surfaced in the health snapshot so it stops hiding behind a green crawl.
EXTRACTION_BROKEN = "extraction_broken"
_MIN_ARTICLES_FOR_BROKEN = 15


def _now() -> datetime:
    return datetime.now(timezone.utc)


def extraction_broken_ids(db: Session, min_total: int = _MIN_ARTICLES_FOR_BROKEN) -> set[str]:
    """Source ids that have produced >= ``min_total`` articles but 0 ``processed``.

    One cheap GROUP BY over ``articles`` — the signal that a source's extraction
    is returning junk (or the publisher is purely off-topic) even though the
    crawl itself reports success. Conservative ``min_total`` avoids flagging a
    young or low-volume source that simply hasn't surfaced a kept article yet.
    """
    from sqlalchemy import func as _func
    from sqlalchemy import select as _select

    from app.models.article import Article, ArticleStatus

    rows = db.execute(
        _select(
            Article.source_id,
            _func.count().label("total"),
            _func.count()
            .filter(Article.status == ArticleStatus.processed)
            .label("proc"),
        )
        .where(Article.source_id.isnot(None))
        .group_by(Article.source_id)
    ).all()
    return {
        str(sid) for sid, total, proc in rows if total >= min_total and (proc or 0) == 0
    }


def classify(source: Source, now: datetime | None = None) -> str:
    """Return one of healthy | degraded | failed | stale | paused."""
    now = now or _now()
    stale_hours = settings.health_stale_hours
    threshold = settings.health_failure_threshold

    if source.status == SourceStatus.paused:
        return "paused"
    if source.status == SourceStatus.failed:
        return "failed"
    if (source.consecutive_failures or 0) >= threshold or source.status == SourceStatus.degraded:
        return "degraded"

    last = source.last_success_at
    if last is None:
        # Never succeeded — only flag once it's been around long enough to judge.
        created = source.created_at
        if (
            source.last_checked_at is not None
            and created is not None
            and (now - created) > timedelta(hours=stale_hours)
        ):
            return "stale"
        return "healthy"
    if (now - last) > timedelta(hours=stale_hours):
        return "stale"
    return "healthy"


def _source_dict(s: Source, health: str) -> dict:
    return {
        "id": str(s.id),
        "name": s.name,
        "url": s.url,
        "status": s.status.value if isinstance(s.status, SourceStatus) else str(s.status),
        "health": health,
        "scraping_method": s.scraping_method.value if s.scraping_method else None,
        "consecutive_failures": s.consecutive_failures or 0,
        "failure_count": s.failure_count or 0,
        "last_success_at": s.last_success_at.isoformat() if s.last_success_at else None,
        "last_checked_at": s.last_checked_at.isoformat() if s.last_checked_at else None,
    }


def evaluate(db: Session) -> dict:
    """Read-only health snapshot: counts by health + the unhealthy source list."""
    now = _now()
    broken = extraction_broken_ids(db)
    counts: Counter = Counter()
    unhealthy: list[dict] = []
    for s in db.query(Source).all():
        h = classify(s, now)
        # Overlay extraction_broken on an otherwise-"healthy" source: the crawl
        # works but the source has never yielded a processed article.
        if h == "healthy" and str(s.id) in broken:
            h = EXTRACTION_BROKEN
        counts[h] += 1
        if h in UNHEALTHY or h == EXTRACTION_BROKEN:
            unhealthy.append(_source_dict(s, h))
    unhealthy.sort(key=lambda x: x["consecutive_failures"], reverse=True)
    return {"counts": dict(counts), "unhealthy": unhealthy, "checked_at": now.isoformat()}


def _recipients() -> list[str]:
    recips = [r.strip() for r in settings.health_alert_recipients.split(",") if r.strip()]
    if not recips and settings.smtp_from:
        recips = [settings.smtp_from.strip()]
    return recips


def _send_alert(newly: list[dict], recovered: list[dict]) -> str:
    """Email + Slack the transition summary. Returns a short status string."""
    n = len(newly)
    subject = f"CI Scientists — {n} source{'s' if n != 1 else ''} need attention"

    def _row(d: dict) -> str:
        last = d["last_success_at"] or "never"
        return (
            f'<li style="margin:0 0 8px;"><b>{_html.escape(d["name"])}</b> '
            f'<span style="color:#64748b;">[{d["health"]}, {d["consecutive_failures"]} '
            f'consecutive fails, last success {_html.escape(str(last))}]</span><br>'
            f'<a href="{_html.escape(d["url"])}" style="color:#0f766e;font-size:12px;">'
            f'{_html.escape(d["url"])}</a></li>'
        )

    parts = []
    if newly:
        parts.append(f'<h2 style="font-size:14px;color:#b91c1c;">Newly unhealthy ({len(newly)})</h2>'
                     f'<ul style="padding-left:18px;">{"".join(_row(d) for d in newly)}</ul>')
    if recovered:
        parts.append(f'<h2 style="font-size:14px;color:#0f766e;">Recovered ({len(recovered)})</h2>'
                     f'<ul style="padding-left:18px;">{"".join(_row(d) for d in recovered)}</ul>')
    html = wrap_html("Source health update", "".join(parts))
    text = "\n".join(
        [f"Newly unhealthy: {len(newly)}"]
        + [f"  - {d['name']} [{d['health']}] {d['url']}" for d in newly]
        + ([f"Recovered: {len(recovered)}"] if recovered else [])
    )

    bits = []
    recips = _recipients()
    if recips:
        ok, err = send_email(subject, html, text, recips)
        bits.append("email:ok" if ok else f"email:{err}")
    else:
        bits.append("email:no-recipients")
    ok, err = send_slack(subject, text[:2900])
    bits.append("slack:ok" if ok else f"slack:{err}")
    return "; ".join(bits)


def run_health_check(db: Session, notify: bool = True) -> dict:
    """Detect breakages/recoveries since last run; alert on transitions."""
    now = _now()
    newly: list[dict] = []
    recovered: list[dict] = []

    for s in db.query(Source).all():
        h = classify(s, now)
        if h in UNHEALTHY:
            if s.health_notified_at is None:
                s.health_notified_at = now
                newly.append(_source_dict(s, h))
        else:
            if s.health_notified_at is not None:
                s.health_notified_at = None
                recovered.append(_source_dict(s, h))
    db.commit()

    detail = ""
    if notify and settings.health_alert_enabled and (newly or recovered):
        detail = _send_alert(newly, recovered)
        logger.info("source-health alert: newly=%d recovered=%d (%s)", len(newly), len(recovered), detail)

    snapshot = evaluate(db)
    broken_n = snapshot["counts"].get(EXTRACTION_BROKEN, 0)
    if broken_n:
        logger.warning(
            "source-health: %d source(s) extraction_broken (crawl succeeds but 0 "
            "processed — boilerplate-only; candidates for force_browser / RSS)",
            broken_n,
        )
    return {
        "newly": len(newly),
        "recovered": len(recovered),
        "notified": bool(newly or recovered),
        "delivery": detail,
        "counts": snapshot["counts"],
    }

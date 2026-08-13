"""The post-landing alert pass — the second AI run, after the article is in the feed.

Alerting used to be a statement inside enrichment, one line before the only commit. That meant the
verdict was reached before the article was visible anywhere, against a ``feed_key`` that the
membership PROMOTE might rewrite two statements later, using a hand-written switch over
``event_type`` that could only ever produce 17 of the 47 topics an analyst can tick.

Now it is its own stage:

    enrich commits  ->  article is IN the feed  ->  sweep finds it  ->  decide_alert(article, feed)

``decide_alert`` reads the feed's ticked matrix, asks the model which of the criteria ticked **at
this article's band** the article satisfies, and writes an Alert only if something matched. Every
decision — fired or not — is recorded in ``alert_evaluations``, which is simultaneously the
idempotency key, the "already evaluated" marker and the answer to "why wasn't I told about this".

Queue discipline: ``celery_worker`` serves only crawl, crawl_low, filter, enrich, dispatch and
ctgov. A task routed anywhere else is silently never consumed — it does not error, it just never
runs. The sweep sits on ``dispatch`` and the per-article work on ``enrich``, so the sweep never
sits on the queue it feeds.
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.config import settings
from app.database import SessionLocal
from app.models.alert import Alert, AlertEvaluation, AlertStatus, AlertType
from app.models.article import Article
from app.models.article_feed import ArticleFeed
from app.models.enrichment import ArticleAIAnalysis
from workers.celery_app import celery_app

logger = logging.getLogger(__name__)

#: How far back the sweep looks. Generous on purpose: the evaluation ledger makes re-scanning the
#: same window free, so the window only has to be longer than the worst-case enrich backlog.
LOOKBACK_HOURS = 48

#: Per-feed cap for one sweep tick, mirroring the alert-candidates endpoint. A busy feed that hits
#: it is LOGGED rather than silently truncated — a cap nobody can see reads as "nothing to alert".
SCAN_CAP = 500


def _pending(db, feed_key: str, since: datetime) -> list[tuple]:
    """(article, analysis) pairs in this feed that have landed and not been evaluated.

    Membership comes from ``article_feeds`` — the plane the analyst's matrix is keyed on. Rows
    still ``filtered_out``/``duplicate`` are skipped: the first never landed, and the second was
    folded into a primary by dedup, which runs AFTER enrichment commits and can therefore un-land
    an article this sweep would otherwise have alerted on.
    """
    evaluated = select(AlertEvaluation.article_id).where(AlertEvaluation.feed_key == feed_key)
    return db.execute(
        select(Article, ArticleAIAnalysis)
        .join(ArticleFeed, ArticleFeed.article_id == Article.id)
        .join(ArticleAIAnalysis, ArticleAIAnalysis.article_id == Article.id)
        .where(
            ArticleFeed.feed_key == feed_key,
            Article.scraped_at >= since,
            Article.status.notin_(("filtered_out", "duplicate")),
            Article.id.notin_(evaluated),
        )
        # OLDEST FIRST. This ordering is load-bearing, not cosmetic. With newest-first the rows
        # the cap discards are the OLDEST ones — which are precisely the rows about to fall out of
        # the LOOKBACK_HOURS window, so they are lost permanently rather than deferred, and the
        # "will be picked up next tick" warning below is simply untrue for them. Oldest-first makes
        # the cap a genuine deferral: what it drops is the newest, which the next tick still sees.
        .order_by(Article.scraped_at.asc())
        .limit(SCAN_CAP + 1)
    ).all()


@celery_app.task(name="workers.alert_tasks.sweep_alert_candidates", queue="dispatch")
def sweep_alert_candidates() -> dict:
    """Find landed, not-yet-evaluated articles per enabled feed and dispatch one task each."""
    if not settings.auto_alert_enabled:
        return {"status": "disabled"}

    since = datetime.now(timezone.utc) - timedelta(hours=LOOKBACK_HOURS)
    dispatched = 0
    capped: list[str] = []
    with SessionLocal() as db:
        from app.indications import get_enabled_keys
        for feed_key in get_enabled_keys(db):
            rows = _pending(db, feed_key, since)
            if len(rows) > SCAN_CAP:
                capped.append(feed_key)
                rows = rows[:SCAN_CAP]
            for article, _analysis in rows:
                decide_alert.delay(str(article.id), feed_key)
                dispatched += 1

    if capped:
        # Never let a cap be invisible. A silently truncated scan looks identical to a quiet day.
        logger.warning(
            "sweep_alert_candidates: hit the %d-row cap on %s — the tail was not evaluated this "
            "tick and will be picked up next tick", SCAN_CAP, ", ".join(capped),
        )
    return {"dispatched": dispatched, "capped": capped}


@celery_app.task(
    name="workers.alert_tasks.decide_alert", queue="enrich", bind=True, max_retries=2
)
def decide_alert(self, article_id: str, feed_key: str) -> dict:
    """Decide, for ONE (article, feed), whether a ticked criteria cell fires.

    The rule, in full: the cell at [a topic the model says this article is about, the band the
    article inherited from its keyword row] must be ticked. Priority is the column selector, not
    a threshold — a LOW article whose Low cell is ticked alerts.
    """
    from app.alert_criteria import load_criteria
    from app.criteria_match import match_criteria

    with SessionLocal() as db:
        article = db.get(Article, article_id)
        analysis = db.execute(
            select(ArticleAIAnalysis).where(ArticleAIAnalysis.article_id == article_id)
        ).scalar_one_or_none()
        if article is None or analysis is None:
            return {"article_id": article_id, "status": "not_found"}
        # Dedup runs after enrich commits and can un-land an article between the sweep and here.
        if str(getattr(article.status, "value", article.status)) in ("filtered_out", "duplicate"):
            return {"article_id": article_id, "status": "not_visible"}

        # THE BAND FOR *THIS* FEED, not the article's single scalar.
        #
        # `analysis.priority` is inherited from the one feed that surfaced the article. This task
        # runs per feed, so using the scalar meant feed B's alert matrix was indexed at feed A's
        # column: an article a BC_HRP rule banded HIGH was evaluated against MASH's High column
        # even where MASH's own analyst had banded it Low. `article_feeds.keyword_priority` now
        # carries the per-feed band, written by enrich after PROMOTE.
        #
        # Falls back to the scalar when NULL, which means "written before this existed" — every
        # article enriched since carries an explicit value, including 'ignore'.
        band = db.execute(
            select(ArticleFeed.keyword_priority).where(
                ArticleFeed.article_id == article_id, ArticleFeed.feed_key == feed_key
            )
        ).scalar_one_or_none()
        if not band:
            band = getattr(analysis.priority, "value", analysis.priority)
        crit = load_criteria(db, feed_key)

        # Only the labels ticked at THIS article's band can fire, so only those are offered to
        # the model. Nothing ticked at this band => no LLM call at all.
        labels = sorted(t for (t, b) in crit["cells"] if b == str(band or "").lower())
        if not labels:
            return _record(db, article, analysis, feed_key, band, [], None,
                           "no criteria ticked at this band", None)

        from app.alert_criteria import passes_filters
        if not passes_filters(analysis, article, crit["filters"], feed_key):
            return _record(db, article, analysis, feed_key, band, [], None,
                           "excluded by the feed's additional filters", None)

        verdict = match_criteria(article, analysis, labels, crit.get("triggers"))
        matched = verdict["matched"]
        if not matched:
            return _record(db, article, analysis, feed_key, band, [], None,
                           verdict["reasoning"], verdict["body_available"])

        alert = _build_alert(article, analysis, feed_key, matched, verdict)
        db.add(alert)
        db.flush()
        return _record(db, article, analysis, feed_key, band, matched, alert.id,
                       verdict["reasoning"], verdict["body_available"])


def _build_alert(article, analysis, feed_key: str, matched: list[str], verdict: dict) -> Alert:
    """The review-queue alert. NEVER auto-sends — a human approves it, which delivers it."""
    subject = (analysis.headline or article.title or "CI Scientists Alert")[:512]
    bits = [analysis.summary, analysis.competitive_implications]
    if analysis.recommended_action:
        bits.append(f"Recommended action: {analysis.recommended_action}")
    bits.append(f"Matched criteria: {'; '.join(matched)}")
    return Alert(
        article_id=article.id,
        alert_type=AlertType.real_time,
        subject=subject,
        body_text="\n\n".join(b for b in bits if b),
        status=AlertStatus.pending_review,
        confidence_threshold_passed=bool((analysis.confidence_score or 0) >= 0.7),
        origin="criteria",
        feed_key=feed_key,
        matched_topics=matched,
        match_reasoning=verdict.get("reasoning"),
        body_available=verdict.get("body_available"),
    )


def _record(db, article, analysis, feed_key, band, matched, alert_id, reasoning,
            body_available) -> dict:
    """Commit the verdict. The UNIQUE on (article_id, feed_key) is the at-most-once guard.

    It has to be the database, not a read-then-write check: the old inline guard was an EXISTS
    with no unique index behind it, safe only because it shared a transaction with the uniquely
    constrained analysis INSERT. That accident does not survive the move into a separate task,
    and the worker runs task_acks_late with retries, so a redelivered task WILL race itself.
    """
    db.add(AlertEvaluation(
        article_id=article.id, feed_key=feed_key, fired=bool(matched),
        matched_topics=matched or None, reasoning=reasoning, band=band,
        body_available=body_available, alert_id=alert_id,
    ))
    try:
        db.commit()
    except IntegrityError:
        # Another delivery of this same task got there first. Its Alert is committed and ours is
        # rolled back with the evaluation row — which is exactly the intended outcome.
        db.rollback()
        return {"article_id": str(article.id), "feed_key": feed_key, "status": "already_evaluated"}
    return {
        "article_id": str(article.id), "feed_key": feed_key,
        "fired": bool(matched), "matched": matched, "band": band,
    }

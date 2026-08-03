"""Analytics API — ingest trends, distributions and top entities.

Complements ``/dashboard/stats`` (the funnel + fleet-health snapshot) with
the time-series and entity views that power the Analytics page: how much news
is coming in, how it splits by feed / priority / event type, and which
companies and molecules dominate the coverage.
"""
from __future__ import annotations

from collections import Counter
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import settings
from app.database import get_db
from app.dependencies import get_current_user, require_admin, require_section
from app.entitlements import ALL, get_visible_indications
from app.models.alert import ArticleAlertOutput
from app.models.article import Article, ArticleEntity, ArticleStatus, EntityType
from app import membership
from app.models.article_feed import ArticleFeed
from app.models.enrichment import ArticleAIAnalysis
from app.schemas.analytics import AnalyticsOverview, EntityCount, TrendPoint
from app.scope_gateway import scope_clause
from app.sponsor_class import is_noncommercial

# NO router-level section gate: the three routes here belong to DIFFERENT sections.
# /overview and /costs are the Console; /competitive is the Competitors Insights tab
# (src/entities/api.ts competitiveAnalytics). A single router gate 403s one of them.
router = APIRouter(prefix="/analytics", tags=["analytics"])


def _count(db: Session, model, *filters) -> int:
    return db.execute(
        select(func.count()).select_from(model).where(*filters)
    ).scalar_one()


def _arts(visible) -> list:
    """The ArticleAIAnalysis tenant-scope clause for ``visible`` as a splat-able list
    (``[]`` for ALL — no filter, today's behavior). Splat into a count/where over
    ArticleAIAnalysis so the aggregate counts only entitled content (mechanism #1)."""
    clause = scope_clause("ArticleAIAnalysis", visible)
    return [] if clause is None else [clause]


def _enum_value(key: object) -> str:
    """Normalise an enum/str group-by key to a plain string."""
    return key.value if hasattr(key, "value") else str(key)


def _top_entities(
    db: Session, entity_type: EntityType, limit: int, exclude_noncommercial: bool = False
) -> list[EntityCount]:
    """Top normalized entities of one type, by article-mention count.

    ``exclude_noncommercial`` drops academic/government/financial orgs (NIH,
    NHS, banks) so "Top Companies" shows real competitors — over-fetch then
    truncate so the requested ``limit`` of companies is preserved.
    """
    rows = db.execute(
        select(
            ArticleEntity.normalized_value,
            func.count().label("n"),
        )
        .where(
            ArticleEntity.entity_type == entity_type,
            ArticleEntity.normalized_value.isnot(None),
        )
        .group_by(ArticleEntity.normalized_value)
        .order_by(func.count().desc())
        .limit(min(limit * 4, 200) if exclude_noncommercial else limit)
    ).all()
    out = [
        EntityCount(name=name, count=n)
        for name, n in rows
        if name and not (exclude_noncommercial and is_noncommercial(name))
    ]
    return out[:limit]


@router.get(
    "/overview",
    response_model=AnalyticsOverview,
    dependencies=[Depends(require_section("pipeline"))],
)
def analytics_overview(
    days: int = Query(30, ge=1, le=180, description="Trend window in days"),
    db: Session = Depends(get_db),
    visible=Depends(get_visible_indications),
) -> AnalyticsOverview:
    """Return ingest trend, feed/priority/event splits and top entities.

    The ArticleAIAnalysis-derived metrics (enriched count, on-topic rate, priority
    and event-type splits) are tenant-scoped to ``visible`` (mechanism #1); Article-
    level totals/ingest/feed splits are over the Article table, which is not a
    gateway-scoped model, so they are unchanged."""
    cutoff = datetime.now(timezone.utc) - timedelta(days=days)
    arts = _arts(visible)

    # ── Daily ingest trend ────────────────────────────────────────────────
    day = func.date_trunc("day", Article.scraped_at)
    trend_rows = db.execute(
        select(day.label("d"), func.count())
        .where(Article.scraped_at >= cutoff)
        .group_by("d")
        .order_by("d")
    ).all()
    daily_ingest = [
        TrendPoint(date=d.strftime("%Y-%m-%d"), count=n)
        for d, n in trend_rows
        if d is not None
    ]

    # ── Totals + relevance rate ───────────────────────────────────────────
    total = _count(db, Article)
    enriched = _count(db, ArticleAIAnalysis, *arts)
    duplicates = _count(db, Article, Article.status == ArticleStatus.duplicate)
    processed = _count(db, Article, Article.status == ArticleStatus.processed)
    filtered = _count(db, Article, Article.status == ArticleStatus.filtered_out)
    decided = processed + filtered
    relevance_rate = round(processed / decided, 4) if decided else 0.0
    # Real on-topic share: enriched articles whose subject_match isn't an explicit
    # False (the same signal the feed's "On-topic monitoring" lens uses). Scoped with
    # the same `arts` clause as `enriched` so the ratio's numerator and denominator agree.
    on_topic = _count(db, ArticleAIAnalysis, ArticleAIAnalysis.subject_match.isnot(False), *arts)
    on_topic_rate = round(on_topic / enriched, 4) if enriched else 0.0

    # ── Distributions ─────────────────────────────────────────────────────
    # P2 B2 read-switch: flag-OFF counts by the scalar Article.feed_key (byte-identical);
    # flag-ON counts distinct articles per authoritative article_feeds membership (an article in
    # N feeds counts toward each).
    if settings.ingest_nm_expand:
        _by_feed_q = (
            select(ArticleFeed.feed_key, func.count(func.distinct(ArticleFeed.article_id)))
            .group_by(ArticleFeed.feed_key)
        )
    else:
        _by_feed_q = (
            select(Article.feed_key, func.count())
            .where(Article.feed_key.isnot(None))
            .group_by(Article.feed_key)
        )
    by_feed = {_enum_value(k): v for k, v in db.execute(_by_feed_q).all()}
    by_priority = {
        _enum_value(k): v
        for k, v in db.execute(
            select(ArticleAIAnalysis.priority, func.count())
            .where(ArticleAIAnalysis.priority.isnot(None), *arts)
            .group_by(ArticleAIAnalysis.priority)
        ).all()
    }
    by_event_type = {
        _enum_value(k): v
        for k, v in db.execute(
            select(ArticleAIAnalysis.event_type, func.count())
            .where(ArticleAIAnalysis.event_type.isnot(None), *arts)
            .group_by(ArticleAIAnalysis.event_type)
        ).all()
    }

    return AnalyticsOverview(
        range_days=days,
        total_articles=total,
        enriched_articles=enriched,
        duplicate_articles=duplicates,
        relevance_rate=relevance_rate,
        on_topic_rate=on_topic_rate,
        daily_ingest=daily_ingest,
        by_feed=by_feed,
        by_priority=by_priority,
        by_event_type=by_event_type,
        top_companies=_top_entities(db, EntityType.company, 10, exclude_noncommercial=True),
        top_molecules=_top_entities(db, EntityType.molecule, 10),
    )


@router.get(
    "/competitive",
    # Competitors > Insights, not the Console.
    dependencies=[Depends(require_section("competitors"))],
)
def competitive(
    days: int = Query(90, ge=7, le=365, description="Window in days"),
    top: int = Query(10, ge=3, le=25),
    db: Session = Depends(get_db),
    visible=Depends(get_visible_indications),
) -> dict:
    """Leadership view: share-of-voice, weekly activity, event/indication mix.

    The ArticleAIAnalysis-derived event-type and indication mixes are tenant-scoped
    to ``visible`` (mechanism #1) — both row-scoped (only entitled articles) and, for
    the indication tally, value-scoped (a co-occurring unentitled indication on an
    otherwise-entitled article is not counted). Share-of-voice/weekly are over Article/
    ArticleEntity (not gateway-scoped models) and are unchanged."""
    cutoff = datetime.now(timezone.utc) - timedelta(days=days)
    arts = _arts(visible)

    n_distinct = func.count(func.distinct(ArticleEntity.article_id))
    sov_rows = db.execute(
        select(ArticleEntity.normalized_value, n_distinct)
        .join(Article, Article.id == ArticleEntity.article_id)
        .where(
            ArticleEntity.entity_type == EntityType.company,
            ArticleEntity.normalized_value.isnot(None),
            Article.scraped_at >= cutoff,
        )
        .group_by(ArticleEntity.normalized_value)
        .order_by(n_distinct.desc())
        .limit(top)
    ).all()
    total_sov = sum(n for _, n in sov_rows) or 1
    share_of_voice = [
        {"name": nm, "count": n, "pct": round(100 * n / total_sov, 1)}
        for nm, n in sov_rows
    ]

    week = func.date_trunc("week", Article.scraped_at)
    weekly = [
        {"week": w.strftime("%Y-%m-%d"), "count": n}
        for w, n in db.execute(
            select(week.label("w"), func.count())
            .where(Article.scraped_at >= cutoff)
            .group_by("w").order_by("w")
        ).all()
        if w is not None
    ]

    by_event_type = [
        {"label": _enum_value(k), "count": v}
        for k, v in db.execute(
            select(ArticleAIAnalysis.event_type, func.count())
            .join(Article, Article.id == ArticleAIAnalysis.article_id)
            .where(ArticleAIAnalysis.event_type.isnot(None), Article.scraped_at >= cutoff, *arts)
            .group_by(ArticleAIAnalysis.event_type)
            .order_by(func.count().desc())
        ).all()
    ]

    ind_counter: Counter = Counter()
    _aia_rows = db.execute(
        select(ArticleAIAnalysis.article_id, ArticleAIAnalysis.content_indications,
               ArticleAIAnalysis.indications)
        .join(Article, Article.id == ArticleAIAnalysis.article_id)
        .where(Article.scraped_at >= cutoff, *arts)
    ).all()
    # About-ness (B4-pre2): the CONTENT membership (article_feeds.is_content) when classified, the
    # feed-stamped value only when NULL — so the indication mix counts what articles are ABOUT, not
    # the surfacing feeds they landed in. Behavior-neutral pre-expansion (is_content == content_inds).
    _content_by_id = membership.content_feed_keys_bulk(db, [aid for aid, _c, _f in _aia_rows])
    for (aid, content_inds, feed_inds) in _aia_rows:
        eff = _content_by_id.get(str(aid), []) if content_inds is not None else feed_inds
        for i in (eff or []):
            # Value-scope: don't count a co-occurring unentitled indication that rode
            # in on an otherwise-entitled (overlapping) article.
            if visible is ALL or i in visible:
                ind_counter[i] += 1
    by_indication = [{"label": k, "count": v} for k, v in ind_counter.most_common()]

    return {
        "range_days": days,
        "share_of_voice": share_of_voice,
        "weekly": weekly,
        "by_event_type": by_event_type,
        "by_indication": by_indication,
    }


# ── LLM cost / token accounting ───────────────────────────────────────────────
# Blended estimated price in USD per 1M tokens (input+output averaged). Matched
# as a case-insensitive substring of the stored model_version (e.g.
# "openai:gpt-4o-mini"). Estimates only — for budgeting, not billing.
_PRICE_PER_M: list[tuple[str, float]] = [
    ("gpt-4o-mini", 0.30),
    ("gpt-4.1-mini", 0.50),
    ("gpt-4o", 5.00),
    ("gpt-4.1", 5.00),
    ("o1-mini", 2.00),
    ("claude-3-5-haiku", 2.00),
    ("claude-haiku", 2.00),
    ("haiku", 2.00),
    ("claude-3-5-sonnet", 6.00),
    ("claude-sonnet", 6.00),
    ("sonnet", 6.00),
    ("claude-3-opus", 22.00),
    ("claude-opus", 22.00),
    ("opus", 22.00),
    ("gemini-1.5-flash", 0.20),
    ("gemini-2.0-flash", 0.20),
    ("flash", 0.20),
    ("gemini-1.5-pro", 3.00),
    ("gemini", 1.50),
    ("deepseek", 0.35),
]
_DEFAULT_RATE = 1.00


def _rate_for(model: str | None) -> float:
    m = (model or "").lower()
    for needle, rate in _PRICE_PER_M:
        if needle in m:
            return rate
    return _DEFAULT_RATE


@router.get("/costs", dependencies=[Depends(require_section("pipeline"))])
def costs(
    days: int = Query(30, ge=1, le=365, description="Window in days"),
    db: Session = Depends(get_db),
    _user=Depends(require_admin),
) -> dict:
    """LLM token usage + estimated cost, by model and by day.

    Sources: article enrichment (``article_ai_analysis``) and on-demand alert
    generation (``article_alert_outputs``) — both persist ``tokens_used`` +
    ``model_version``.

    # scope: internal — platform LLM-spend accounting is an ops/billing view,
    # intentionally fleet-wide (not tenant-scoped); a reviewed per-endpoint decision.
    """
    cutoff = datetime.now(timezone.utc) - timedelta(days=days)

    rows: list[tuple[str | None, int, object]] = []
    for model, tokens, when in db.execute(
        select(
            ArticleAIAnalysis.model_version,
            ArticleAIAnalysis.tokens_used,
            ArticleAIAnalysis.created_at,
        ).where(
            ArticleAIAnalysis.created_at >= cutoff,
            ArticleAIAnalysis.tokens_used.isnot(None),
        )
    ).all():
        rows.append((model, tokens or 0, when))
    for model, tokens, when in db.execute(
        select(
            ArticleAlertOutput.model_version,
            ArticleAlertOutput.tokens_used,
            ArticleAlertOutput.created_at,
        ).where(
            ArticleAlertOutput.created_at >= cutoff,
            ArticleAlertOutput.tokens_used.isnot(None),
        )
    ).all():
        rows.append((model, tokens or 0, when))

    by_model: dict[str, dict] = {}
    by_day: dict[str, dict] = {}
    total_tokens = 0
    total_cost = 0.0
    total_calls = 0
    for model, tokens, when in rows:
        name = model or "unknown"
        rate = _rate_for(name)
        cost = tokens / 1_000_000 * rate
        total_tokens += tokens
        total_cost += cost
        total_calls += 1

        m = by_model.setdefault(name, {"model": name, "calls": 0, "tokens": 0, "est_cost_usd": 0.0})
        m["calls"] += 1
        m["tokens"] += tokens
        m["est_cost_usd"] += cost

        if when is not None:
            day = when.date().isoformat()
            d = by_day.setdefault(day, {"day": day, "tokens": 0, "est_cost_usd": 0.0})
            d["tokens"] += tokens
            d["est_cost_usd"] += cost

    models_list = sorted(by_model.values(), key=lambda x: x["tokens"], reverse=True)
    for m in models_list:
        m["est_cost_usd"] = round(m["est_cost_usd"], 4)
    days_list = sorted(by_day.values(), key=lambda x: x["day"])
    for d in days_list:
        d["est_cost_usd"] = round(d["est_cost_usd"], 4)

    return {
        "range_days": days,
        "totals": {
            "calls": total_calls,
            "tokens": total_tokens,
            "est_cost_usd": round(total_cost, 2),
        },
        "by_model": models_list,
        "by_day": days_list,
    }

"""Feed API — the reader-facing news experience.

A "feed" is, for now, one indication (MASH / AUD / ALD). Each feed lists the
enriched articles the AI tagged for that indication, newest first. This powers
the Home screen and the per-feed news list.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.database import get_db
from app.models.alert import Alert
from app.models.article import Article, ArticleStatus
from app.models.enrichment import ArticleAIAnalysis, Priority
from app.models.source import Source
from app.schemas.feed import (
    FeedHome,
    FeedNewsItem,
    FeedNewsList,
    FeedSummary,
    RelatedArticle,
)

router = APIRouter(prefix="/feed", tags=["feed"])

# Indication feeds shown on the Home screen. Keeping this here (vs the DB)
# until user-created feeds land — see the build plan.
INDICATION_FEEDS: dict[str, tuple[str, str]] = {
    "MASH": (
        "MASH Intelligence",
        "Metabolic dysfunction-associated steatohepatitis (MASH / MASLD / NASH) "
        "— regulatory actions, clinical readouts, pipeline moves and the "
        "competitive landscape.",
    ),
    "AUD": (
        "AUD Intelligence",
        "Alcohol use disorder — treatment approvals, clinical trials, policy "
        "and competitive developments.",
    ),
    "ALD": (
        "ALD Intelligence",
        "Alcohol-associated liver disease, including alcoholic hepatitis — "
        "clinical, regulatory and pipeline news.",
    ),
}

# An article is flagged as an alert when an Alert row exists for it.
_ALERT_EXISTS = (
    select(Alert.id).where(Alert.article_id == Article.id).exists()
)


def _row_to_item(
    article: Article,
    analysis: ArticleAIAnalysis,
    source_name: str | None,
    is_alert: bool,
    duplicates: list[RelatedArticle] | None = None,
) -> FeedNewsItem:
    """Map a (article, analysis, source, is_alert) row to a feed item."""
    # Google-News-sourced articles have no Source row; fall back to the
    # publisher captured from the RSS <source> tag so the UI's "Posted on …"
    # line still works.
    display_source = source_name or article.publisher
    return FeedNewsItem(
        article_id=article.id,
        title=article.title,
        headline=analysis.headline,
        summary=analysis.summary,
        key_facts=analysis.key_facts,
        event_type=analysis.event_type,
        priority=analysis.priority,
        priority_score=analysis.priority_score,
        indications=analysis.indications,
        companies=analysis.companies,
        products=analysis.products,
        source_name=display_source,
        url=article.canonical_url or article.url,
        published_at=article.published_at,
        scraped_at=article.scraped_at,
        is_alert=is_alert,
        duplicates=duplicates or [],
    )


def duplicates_for(
    db: Session, primary_ids: list
) -> dict:
    """Return ``{primary_id: [RelatedArticle, …]}`` for a set of primaries.

    Looks up every article whose ``duplicate_of`` points at one of the given
    primaries (the semantic-dedup cluster) — the "also reported by" reports.
    """
    if not primary_ids:
        return {}
    rows = db.execute(
        select(Article, Source.name)
        .outerjoin(Source, Source.id == Article.source_id)
        .where(
            Article.duplicate_of.in_(primary_ids),
            Article.status == ArticleStatus.duplicate,
        )
        .order_by(Article.similarity_score.desc().nullslast())
    ).all()
    out: dict = {}
    for art, src in rows:
        out.setdefault(art.duplicate_of, []).append(
            RelatedArticle(
                article_id=art.id,
                title=art.title,
                source_name=src or art.publisher,
                url=art.canonical_url or art.url,
                published_at=art.published_at,
                similarity_score=art.similarity_score,
            )
        )
    return out


def _feed_rows(
    db: Session,
    indication: str,
    *,
    search: str | None = None,
    priority: Priority | None = None,
    event_type: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> tuple[int, list[FeedNewsItem]]:
    """Return (total, items) of enriched articles for one indication feed."""
    # The keyword-rule pipeline tags each article with its feed_key on fetch,
    # so we filter on that instead of the LLM's indications guess.
    # filtered_out = relevance-gated; duplicate = a semantic-dedup copy of an
    # earlier story — both are hidden so the feed shows each story once.
    conditions = [
        Article.feed_key == indication,
        Article.status != ArticleStatus.filtered_out,
        Article.status != ArticleStatus.duplicate,
    ]
    if search:
        conditions.append(
            or_(
                Article.title.ilike(f"%{search}%"),
                ArticleAIAnalysis.headline.ilike(f"%{search}%"),
                ArticleAIAnalysis.summary.ilike(f"%{search}%"),
            )
        )
    if priority is not None:
        conditions.append(ArticleAIAnalysis.priority == priority)
    if event_type:
        conditions.append(ArticleAIAnalysis.event_type == event_type)

    total = db.execute(
        select(func.count())
        .select_from(Article)
        .join(ArticleAIAnalysis, ArticleAIAnalysis.article_id == Article.id)
        .where(*conditions)
    ).scalar_one()

    rows = db.execute(
        select(Article, ArticleAIAnalysis, Source.name, _ALERT_EXISTS)
        .join(ArticleAIAnalysis, ArticleAIAnalysis.article_id == Article.id)
        .outerjoin(Source, Source.id == Article.source_id)
        .where(*conditions)
        .order_by(Article.scraped_at.desc().nullslast())
        .limit(limit)
        .offset(offset)
    ).all()

    dup_map = duplicates_for(db, [a.id for a, _an, _src, _al in rows])
    items = [
        _row_to_item(a, an, src, bool(al), dup_map.get(a.id, []))
        for a, an, src, al in rows
    ]
    return total, items


@router.get("/home", response_model=FeedHome)
def feed_home(db: Session = Depends(get_db)) -> FeedHome:
    """Home screen — one card per indication feed with its latest items."""
    feeds: list[FeedSummary] = []
    for indication, (label, description) in INDICATION_FEEDS.items():
        total, items = _feed_rows(db, indication, limit=4)
        alert_count = sum(1 for it in items if it.is_alert)
        # alert_count over the whole feed, not just the preview slice:
        alert_total = db.execute(
            select(func.count())
            .select_from(Alert)
            .join(Article, Article.id == Alert.article_id)
            .where(Article.feed_key == indication)
        ).scalar_one()
        feeds.append(
            FeedSummary(
                indication=indication,
                label=label,
                description=description,
                total=total,
                alert_count=alert_total or alert_count,
                items=items,
            )
        )
    return FeedHome(feeds=feeds)


@router.get("/{indication}", response_model=FeedNewsList)
def feed_detail(
    indication: str,
    db: Session = Depends(get_db),
    search: str | None = Query(default=None),
    priority: Priority | None = Query(default=None),
    event_type: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
) -> FeedNewsList:
    """Full paginated news list for one indication feed."""
    key = indication.upper()
    if key not in INDICATION_FEEDS:
        raise HTTPException(status_code=404, detail=f"Unknown feed: {indication}")
    label, description = INDICATION_FEEDS[key]
    total, items = _feed_rows(
        db, key, search=search, priority=priority,
        event_type=event_type, limit=limit, offset=offset,
    )
    return FeedNewsList(
        indication=key,
        label=label,
        description=description,
        total=total,
        limit=limit,
        offset=offset,
        items=items,
    )

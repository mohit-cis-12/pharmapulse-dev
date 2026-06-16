"""Search Archive API — keyword + semantic search over the article corpus.

* ``keyword``  — case-insensitive substring match on title / cleaned text /
  AI headline + summary.
* ``semantic`` — embed the query, then pgvector cosine search over
  ``article_embeddings`` (the HNSW index makes this fast). Falls back to
  keyword search when embeddings are unavailable.

Both modes exclude relevance-gated and semantically-duplicated articles.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.database import get_db
from app.dependencies import get_current_user
from app.entitlements import get_visible_indications
from app.models.article import Article, ArticleEntity, ArticleStatus, EntityType
from app.models.enrichment import ArticleAIAnalysis, ArticleEmbedding
from app.schemas.search import SearchResultItem, SearchResults
from app.scope_gateway import scope_clause

router = APIRouter(prefix="/search", tags=["search"])

# Articles in these states never appear in search results.
_HIDDEN_STATUSES = [ArticleStatus.filtered_out, ArticleStatus.duplicate]


def _to_item(
    article: Article,
    analysis: ArticleAIAnalysis | None,
    similarity: float | None,
) -> SearchResultItem:
    return SearchResultItem(
        article_id=article.id,
        title=article.title,
        headline=analysis.headline if analysis else None,
        summary=analysis.summary if analysis else None,
        url=article.canonical_url or article.url,
        feed_key=article.feed_key,
        event_type=analysis.event_type if analysis else None,
        priority=analysis.priority if analysis else None,
        published_at=article.published_at,
        scraped_at=article.scraped_at,
        similarity=round(similarity, 4) if similarity is not None else None,
    )


def _keyword_search(db: Session, q: str, limit: int, visible) -> list[SearchResultItem]:
    """Case-insensitive substring search, newest first. Tenant-scoped: a result is
    visible iff its analysis content_indications overlaps `visible` (no-op for ALL).
    Under scope the analysis-overlap predicate makes the outer-join effectively inner
    (un-enriched articles aren't entitled), which is the intended fail-closed behavior."""
    like = f"%{q}%"
    where = [
        Article.status.notin_(_HIDDEN_STATUSES),
        or_(
            Article.title.ilike(like),
            Article.cleaned_text.ilike(like),
            ArticleAIAnalysis.headline.ilike(like),
            ArticleAIAnalysis.summary.ilike(like),
        ),
    ]
    art_clause = scope_clause("ArticleAIAnalysis", visible)
    if art_clause is not None:
        where.append(art_clause)
    rows = db.execute(
        select(Article, ArticleAIAnalysis)
        .outerjoin(
            ArticleAIAnalysis, ArticleAIAnalysis.article_id == Article.id
        )
        .where(*where)
        .order_by(Article.scraped_at.desc().nullslast())
        .limit(limit)
    ).all()
    return [_to_item(a, an, None) for a, an in rows]


def _semantic_search(db: Session, q: str, limit: int, visible) -> list[SearchResultItem]:
    """Embedding cosine search; falls back to keyword if embeddings are off.
    Tenant-scoped on the analysis content_indications (no-op for ALL)."""
    from app.embeddings import embed_text

    vec = embed_text(q)
    if vec is None:
        return _keyword_search(db, q, limit, visible)

    where = [Article.status.notin_(_HIDDEN_STATUSES)]
    art_clause = scope_clause("ArticleAIAnalysis", visible)
    if art_clause is not None:
        where.append(art_clause)
    rows = db.execute(
        select(
            Article,
            ArticleAIAnalysis,
            ArticleEmbedding.embedding.cosine_distance(vec).label("dist"),
        )
        .join(ArticleEmbedding, ArticleEmbedding.article_id == Article.id)
        .outerjoin(
            ArticleAIAnalysis, ArticleAIAnalysis.article_id == Article.id
        )
        .where(*where)
        .order_by("dist")
        .limit(limit)
    ).all()
    return [_to_item(a, an, 1.0 - float(dist)) for a, an, dist in rows]


@router.get("", response_model=SearchResults)
def search(
    q: str = Query(..., min_length=1, description="Search query"),
    mode: str = Query("keyword", pattern="^(keyword|semantic)$"),
    limit: int = Query(30, ge=1, le=100),
    db: Session = Depends(get_db),
    visible=Depends(get_visible_indications),
) -> SearchResults:
    """Search the article archive by keyword or semantic similarity (tenant-scoped)."""
    query = q.strip()
    if not query:
        return SearchResults(query=query, mode=mode, total=0, items=[])
    items = (
        _semantic_search(db, query, limit, visible)
        if mode == "semantic"
        else _keyword_search(db, query, limit, visible)
    )
    return SearchResults(query=query, mode=mode, total=len(items), items=items)


# ── Command palette (⌘K) ──────────────────────────────────────────────────────
_CMD_ENTITY_TYPES = [EntityType.company, EntityType.product, EntityType.molecule]


class CommandEntity(BaseModel):
    entity_type: str
    name: str
    article_count: int


class CommandArticle(BaseModel):
    article_id: str
    title: str | None
    url: str | None
    event_type: str | None
    priority: str | None


class CommandResults(BaseModel):
    query: str
    entities: list[CommandEntity]
    articles: list[CommandArticle]


@router.get("/command", response_model=CommandResults)
def command_search(
    q: str = Query(..., min_length=1),
    db: Session = Depends(get_db),
    _user=Depends(get_current_user),
    visible=Depends(get_visible_indications),
) -> CommandResults:
    """Compact cross-entity + article search powering the ⌘K command palette.

    The article hits are tenant-scoped via _keyword_search; entity hits are over
    ArticleEntity (not a gateway-scoped model)."""
    query = q.strip()
    if not query:
        return CommandResults(query=query, entities=[], articles=[])

    like = f"%{query}%"
    cnt = func.count(func.distinct(ArticleEntity.article_id))
    erows = db.execute(
        select(ArticleEntity.entity_type, ArticleEntity.normalized_value, cnt)
        .where(
            ArticleEntity.entity_type.in_(_CMD_ENTITY_TYPES),
            ArticleEntity.normalized_value.isnot(None),
            ArticleEntity.normalized_value.ilike(like),
        )
        .group_by(ArticleEntity.entity_type, ArticleEntity.normalized_value)
        .order_by(cnt.desc())
        .limit(6)
    ).all()
    entities = [
        CommandEntity(
            entity_type=et.value if hasattr(et, "value") else str(et),
            name=nv,
            article_count=c,
        )
        for et, nv, c in erows
    ]

    articles = [
        CommandArticle(
            article_id=str(it.article_id),
            title=it.title,
            url=it.url,
            event_type=it.event_type,
            priority=(it.priority.value if hasattr(it.priority, "value") else it.priority),
        )
        for it in _keyword_search(db, query, 6, visible)
    ]
    return CommandResults(query=query, entities=entities, articles=articles)

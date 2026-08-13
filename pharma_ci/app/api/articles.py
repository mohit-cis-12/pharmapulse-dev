"""Articles API — list/filter articles and inspect a single enriched article."""
from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.database import get_db
from app.dependencies import get_current_user, require_section
from app.entitlements import get_visible_indications, require_article_visible
from app.models.alert import (
    Alert,
    AlertStatus,
    ArticleAlertOutput,
    ReviewAction,
    ReviewActionType,
)
from app.models.article import Article, ArticleEntity, ArticleStatus, FilterStage
from app.models.enrichment import ArticleAIAnalysis, ArticleFilterLog
from app.models.source import Source
from app.models.user import User
from app.schemas.article import (
    ArticleAIAnalysisRead,
    ArticleDetail,
    ArticleEntityRead,
    ArticleList,
    ArticleRead,
)
from app.schemas.feed import RelatedArticle
from app.scope_gateway import scope_clause

# /articles backs BOTH the News reader and the Console's Articles + audit-trail tabs
# (src/pipeline/views/ArticlesView.tsx), so the gate is ANY-of. Gating it to News alone
# would 403 the Console for a member granted view.pipeline.
router = APIRouter(
    prefix="/articles",
    tags=["articles"],
    dependencies=[Depends(require_section("news", "pipeline"))],
)


@router.get("", response_model=ArticleList)
def list_articles(
    db: Session = Depends(get_db),
    visible=Depends(get_visible_indications),
    status: ArticleStatus | None = Query(default=None),
    filter_stage: FilterStage | None = Query(default=None),
    source_id: uuid.UUID | None = Query(default=None),
    indication: str | None = Query(
        default=None, description="Filter by AI-tagged indication key"
    ),
    search: str | None = Query(default=None, description="Case-insensitive title search"),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
) -> ArticleList:
    """Return a paginated, filterable list of articles, newest first."""
    filters = []
    if status is not None:
        filters.append(Article.status == status)
    if filter_stage is not None:
        filters.append(Article.filter_stage_reached == filter_stage)
    if source_id is not None:
        filters.append(Article.source_id == source_id)
    if search:
        filters.append(Article.title.ilike(f"%{search}%"))
    if indication:
        filters.append(ArticleAIAnalysis.indications.any(indication))
    # Tenant scope (mechanism #1): restrict to articles whose AI analysis's
    # content_indications overlaps the entitlement, via a subquery (not a join, to
    # avoid a double-join with the optional `indication` param). Un-enriched articles
    # have no analysis row and so are not visible to a tenant. No-op for ALL.
    art_clause = scope_clause("ArticleAIAnalysis", visible)
    if art_clause is not None:
        filters.append(
            Article.id.in_(select(ArticleAIAnalysis.article_id).where(art_clause))
        )

    count_stmt = select(func.count()).select_from(Article)
    rows_stmt = select(Article)
    if indication:
        # Indication lives on the AI analysis row — join it in to filter.
        join_on = ArticleAIAnalysis.article_id == Article.id
        count_stmt = count_stmt.join(ArticleAIAnalysis, join_on)
        rows_stmt = rows_stmt.join(ArticleAIAnalysis, join_on)

    total = db.execute(count_stmt.where(*filters)).scalar_one()

    rows = (
        db.execute(
            rows_stmt.where(*filters)
            .order_by(Article.scraped_at.desc().nullslast())
            .limit(limit)
            .offset(offset)
        )
        .scalars()
        .all()
    )

    return ArticleList(
        total=total,
        limit=limit,
        offset=offset,
        items=[ArticleRead.model_validate(r) for r in rows],
    )


@router.get("/{article_id}", response_model=ArticleDetail)
def get_article(
    article_id: uuid.UUID,
    db: Session = Depends(get_db),
    visible=Depends(get_visible_indications),
) -> ArticleDetail:
    """Return one article with its AI enrichment and extracted entities."""
    require_article_visible(db, article_id, visible)
    article = db.get(Article, article_id)
    if article is None:
        raise HTTPException(status_code=404, detail="Article not found")

    detail = ArticleDetail.model_validate(article)

    analysis = db.execute(
        select(ArticleAIAnalysis).where(ArticleAIAnalysis.article_id == article_id)
    ).scalar_one_or_none()
    if analysis is not None:
        detail.ai_analysis = ArticleAIAnalysisRead.model_validate(analysis)

    entities = (
        db.execute(
            select(ArticleEntity).where(ArticleEntity.article_id == article_id)
        )
        .scalars()
        .all()
    )
    detail.entities = [ArticleEntityRead.model_validate(e) for e in entities]

    # Criteria-origin alerts only, and never a rejected one — the same predicate the feed chip
    # uses, so the two screens can no longer disagree about whether a story alerted.
    fired = db.execute(
        select(Alert)
        .where(
            Alert.article_id == article_id,
            Alert.origin == "criteria",
            Alert.status != AlertStatus.rejected,
        )
        .order_by(Alert.created_at.desc())
    ).scalars().first()
    if fired is not None:
        detail.is_alert = True
        detail.alert_topics = list(fired.matched_topics or [])
        detail.alert_reasoning = fired.match_reasoning

    # For a CT.gov trial-update article, attach the exact version-to-version
    # change (matched by the trial's NCT) so the article page shows what changed.
    if article.content_type == "trial_update":
        from app import trial_change_feed
        nct = trial_change_feed.extract_nct(article.canonical_url, article.url)
        if nct:
            detail.trial_change = trial_change_feed.sidecar_for_nct(db, nct)

    # Semantic-dedup cluster: if this article is a duplicate, link to its
    # primary; if it is a primary, list the reports that duplicate it.
    if article.duplicate_of is not None:
        prow = db.execute(
            select(Article, Source.name)
            .outerjoin(Source, Source.id == Article.source_id)
            .where(Article.id == article.duplicate_of)
        ).first()
        if prow is not None:
            detail.primary = _to_related(prow[0], prow[1])
    else:
        drows = db.execute(
            select(Article, Source.name)
            .outerjoin(Source, Source.id == Article.source_id)
            .where(
                Article.duplicate_of == article_id,
                Article.status == ArticleStatus.duplicate,
            )
            .order_by(Article.similarity_score.desc().nullslast())
        ).all()
        detail.duplicates = [_to_related(a, s) for a, s in drows]

    return detail


def _enum_val(x):
    return x.value if hasattr(x, "value") else x


@router.get("/{article_id}/audit")
def article_audit(
    article_id: uuid.UUID,
    db: Session = Depends(get_db),
    _user: User = Depends(get_current_user),
    visible=Depends(get_visible_indications),
) -> dict:
    """Full provenance chain for an article — 'where did this come from'.

    Surfaces the source, every filter-stage decision (with reason + model used),
    the AI enrichment provenance (model/prompt version, confidence, timing) and
    each generated alert output (template + model + tokens). Read-only.
    """
    require_article_visible(db, article_id, visible)
    article = db.get(Article, article_id)
    if article is None:
        raise HTTPException(status_code=404, detail="Article not found")

    source = db.get(Source, article.source_id) if article.source_id else None

    logs = (
        db.execute(
            select(ArticleFilterLog)
            .where(ArticleFilterLog.article_id == article_id)
            .order_by(ArticleFilterLog.created_at.asc())
        )
        .scalars()
        .all()
    )
    analysis = db.execute(
        select(ArticleAIAnalysis).where(ArticleAIAnalysis.article_id == article_id)
    ).scalar_one_or_none()
    outputs = (
        db.execute(
            select(ArticleAlertOutput)
            .where(ArticleAlertOutput.article_id == article_id)
            .order_by(ArticleAlertOutput.created_at.desc())
        )
        .scalars()
        .all()
    )

    return {
        "article": {
            "id": str(article.id),
            "title": article.title,
            "url": article.canonical_url or article.url,
            "publisher": article.publisher,
            "source_name": source.name if source else None,
            "source_type": _enum_val(source.source_type) if source else None,
            "status": _enum_val(article.status),
            "filter_stage_reached": _enum_val(article.filter_stage_reached),
            "word_count": article.word_count,
            "published_at": article.published_at.isoformat() if article.published_at else None,
            "scraped_at": article.scraped_at.isoformat() if article.scraped_at else None,
            "created_at": article.created_at.isoformat() if article.created_at else None,
        },
        "filter_log": [
            {
                "stage": _enum_val(l.stage),
                "result": _enum_val(l.result),
                "reason": l.reason,
                "matched_keywords": list(l.matched_keywords) if l.matched_keywords else [],
                "model_used": l.model_used,
                "processing_time_ms": l.processing_time_ms,
                "created_at": l.created_at.isoformat() if l.created_at else None,
            }
            for l in logs
        ],
        "analysis": (
            {
                "priority": _enum_val(analysis.priority),
                "priority_score": analysis.priority_score,
                "priority_llm_signal": _enum_val(analysis.priority_llm_signal),
                "event_type": analysis.event_type,
                "confidence_score": analysis.confidence_score,
                "model_version": analysis.model_version,
                "prompt_version": analysis.prompt_version,
                "processing_time_ms": analysis.processing_time_ms,
                "key_facts": analysis.key_facts,
                "created_at": analysis.created_at.isoformat() if analysis.created_at else None,
            }
            if analysis
            else None
        ),
        "alert_outputs": [
            {
                "template_id": o.template_id,
                "template_label": o.template_label,
                "matched_company": o.matched_company,
                "model_version": o.model_version,
                "tokens_used": o.tokens_used,
                "created_at": o.created_at.isoformat() if o.created_at else None,
            }
            for o in outputs
        ],
    }


def _to_related(article: Article, source_name: str | None) -> RelatedArticle:
    """Build a RelatedArticle from an Article row + its Source name."""
    return RelatedArticle(
        article_id=article.id,
        title=article.title,
        source_name=source_name or article.publisher,
        url=article.canonical_url or article.url,
        published_at=article.published_at,
        similarity_score=article.similarity_score,
    )


# Below this many words the stored text is treated as an RSS snippet, not the
# real article body — used to decide whether an on-demand fetch is worthwhile.
_SNIPPET_WORD_LIMIT = 120
# A fetched body must clear this to replace the snippet (mirrors crawl_tasks).
_MIN_FULL_TEXT_WORDS = 90


@router.post("/{article_id}/fetch-fulltext", response_model=ArticleDetail)
def fetch_article_fulltext(
    article_id: uuid.UUID,
    db: Session = Depends(get_db),
    visible=Depends(get_visible_indications),
) -> ArticleDetail:
    """Fetch the WHOLE original article on demand and store it.

    Triggered when the reader opens an article that only has the RSS snippet.
    Uses the stealth fetcher (spoofed Chrome fingerprint, real browser when a
    site needs JS) so a single user-driven fetch never gets bot-flagged — and,
    being on-demand, it only ever fetches the one article being read (no burst).
    Returns the refreshed article detail; if the publisher blocks or paywalls
    the page, the existing snippet is kept and returned unchanged.
    """
    require_article_visible(db, article_id, visible)
    article = db.get(Article, article_id)
    if article is None:
        raise HTTPException(status_code=404, detail="Article not found")

    # Already have a real body — nothing to do. (Pass `visible` explicitly: this is a
    # plain function call, so get_article's Depends default would not resolve.)
    if (article.word_count or 0) >= _SNIPPET_WORD_LIMIT:
        return get_article(article_id, db, visible)

    from crawler.fetcher import fetch_and_extract
    from crawler.spiders.base_spider import content_hash

    # pace=False: a single, user-triggered fetch has no burst to hide.
    result = fetch_and_extract(article.url, pace=False)
    if result and (result.get("word_count") or 0) >= _MIN_FULL_TEXT_WORDS:
        title = (result.get("title") or "").strip()
        body = (result.get("text") or "").strip()
        full = f"{title}\n\n{body}" if title else body
        article.cleaned_text = full
        article.word_count = len(full.split())
        article.content_hash = content_hash(full)
        final_url = (result.get("final_url") or "").strip()
        if final_url and final_url != article.url:
            article.url = final_url
            article.canonical_url = final_url
        db.commit()

    return get_article(article_id, db, visible)


@router.post("/{article_id}/mark-irrelevant", response_model=ArticleRead)
def mark_irrelevant(
    article_id: uuid.UUID,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
    visible=Depends(get_visible_indications),
) -> ArticleRead:
    """Flag an article as irrelevant — drops it from the feed.

    Records a ReviewAction (a clean human 'not relevant' label) so the eval
    harness can harvest it as labeled training/eval data.
    """
    require_article_visible(db, article_id, visible)
    article = db.get(Article, article_id)
    if article is None:
        raise HTTPException(status_code=404, detail="Article not found")
    article.status = ArticleStatus.filtered_out
    db.add(ReviewAction(
        article_id=article.id, user_id=user.id,
        action=ReviewActionType.reject, notes="marked_irrelevant",
    ))
    db.commit()
    db.refresh(article)
    return ArticleRead.model_validate(article)

"""Dashboard API — pipeline-wide stats for the unified UI landing screen."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.database import get_db
from app.dependencies import require_section
from app.entitlements import ALL, get_visible_indications
from app.indications import get_enabled_keys
from app.models.alert import Alert, AlertStatus
from app.models.article import Article
from app.models.article_feed import ArticleFeed
from app.models.document import RawDocument
from app.models.enrichment import ArticleAIAnalysis
from app.models.source import Source, SourceStatus
from app.schemas.dashboard import (
    DashboardStats,
    FunnelStats,
    Last24hStats,
    SourceHealthStats,
)

router = APIRouter(prefix="/dashboard", tags=["dashboard"], dependencies=[Depends(require_section("pipeline"))])


def _count(db: Session, model, *filters) -> int:
    """Return a filtered row count for a model."""
    return db.execute(
        select(func.count()).select_from(model).where(*filters)
    ).scalar_one()


@router.get("/stats", response_model=DashboardStats)
def dashboard_stats(
    db: Session = Depends(get_db),
    visible=Depends(get_visible_indications),
) -> DashboardStats:
    """Return the 3-stage funnel, 24h activity and fleet health in one payload.

    # scope: internal — the funnel (raw→articles→on-topic→enriched→alerts), 24h
    # activity, source fleet-health and status breakdowns are platform pipeline-
    # OPERATIONAL metrics, intentionally fleet-wide (numerators/denominators span
    # the whole corpus; scoping a subset would corrupt the funnel ratios). A
    # tenant-scoped landing dashboard is separate future work. As a conservative
    # extra, the one per-indication element (review_queue_by_indication) is still
    # filtered to the caller's entitlement below. Mechanism #1 / r4.
    """
    cutoff = datetime.now(timezone.utc) - timedelta(hours=24)

    # --- Funnel: the real ingestion path ----------------------------------
    # Topical feeds bypass the legacy 3-stage discovery filter (those counters
    # stay 0 here), so the honest funnel is raw → articles → on-topic → enriched
    # → alerts. "On-topic" = enriched rows whose subject_match isn't an explicit
    # False (the same signal the feed's On-topic lens uses).
    funnel = FunnelStats(
        raw_documents_ingested=_count(db, RawDocument),
        articles_total=_count(db, Article),
        on_topic=_count(db, ArticleAIAnalysis, ArticleAIAnalysis.subject_match.isnot(False)),
        enriched=_count(db, ArticleAIAnalysis),
        alerts_generated=_count(db, Alert),
    )

    # --- Rolling 24h activity --------------------------------------------
    last_24h = Last24hStats(
        raw_documents=_count(db, RawDocument, RawDocument.created_at >= cutoff),
        articles=_count(db, Article, Article.created_at >= cutoff),
        alerts=_count(db, Alert, Alert.created_at >= cutoff),
    )

    # --- Source fleet health ---------------------------------------------
    source_counts = dict(
        db.execute(select(Source.status, func.count()).group_by(Source.status)).all()
    )
    sources = SourceHealthStats(
        total=sum(source_counts.values()),
        active=source_counts.get(SourceStatus.active, 0),
        paused=source_counts.get(SourceStatus.paused, 0),
        degraded=source_counts.get(SourceStatus.degraded, 0),
        failed=source_counts.get(SourceStatus.failed, 0),
        failed_last_24h=_count(
            db,
            Source,
            Source.status == SourceStatus.failed,
            Source.updated_at >= cutoff,
        ),
    )

    # --- Status breakdowns ------------------------------------------------
    articles_by_status = {
        (k.value if hasattr(k, "value") else str(k)): v
        for k, v in db.execute(
            select(Article.status, func.count()).group_by(Article.status)
        ).all()
    }
    alerts_by_status = {
        (k.value if hasattr(k, "value") else str(k)): v
        for k, v in db.execute(
            select(Alert.status, func.count()).group_by(Alert.status)
        ).all()
    }

    # --- Review queue split by indication (MASH / AUD / ALD) -------------
    # P1-C9 (R9-X3 / N1.05 plane authority): count the AUTHORITATIVE article_feeds membership
    # plane, NOT the content_indications cache — so the breakdown reads the same plane the
    # DERIVE reconciler writes from and never races it. SUPERSEDES the prior
    # coalesce(content_indications, indications) basis (mechanism #2 / r4-fleet-coordinator.md
    # §2c). The ArticleAIAnalysis join restricts to LIVE articles: an alert whose article was
    # deleted has no cache row, and its stranded article_feeds membership (if any) is excluded
    # — exactly the exclusion the old aia inner-join gave (see backfill.cleanup_orphan_article_feeds).
    # Gate-equivalent today: tests/test_zero_diff.py proves article_feeds == content_indications
    # ∩ registry for live articles.
    # P1-C4: de-hardcoded — ONE grouped query projected onto the enabled registry keys, so
    # disabling an indication drops it from the breakdown with no deploy; O(1) queries.
    _eff_sub = (
        select(ArticleFeed.feed_key.label("ind"))
        .select_from(Alert)
        .join(ArticleFeed, ArticleFeed.article_id == Alert.article_id)
        .join(ArticleAIAnalysis, ArticleAIAnalysis.article_id == Alert.article_id)
        .where(Alert.status == AlertStatus.pending_review)
        .subquery()
    )
    _counts = {
        row[0]: row[1]
        for row in db.execute(
            select(_eff_sub.c.ind, func.count()).group_by(_eff_sub.c.ind)
        ).all()
        if row[0]
    }
    review_queue_by_indication = {
        k: _counts.get(k, 0)
        for k in get_enabled_keys(db)
        if visible is ALL or k in visible
    }

    return DashboardStats(
        funnel=funnel,
        last_24h=last_24h,
        sources=sources,
        articles_by_status=articles_by_status,
        alerts_by_status=alerts_by_status,
        review_queue_depth=_count(
            db, Alert, Alert.status == AlertStatus.pending_review
        ),
        review_queue_by_indication=review_queue_by_indication,
    )

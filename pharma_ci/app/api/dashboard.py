"""Dashboard API — pipeline-wide stats for the unified UI landing screen."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.database import get_db
from app.models.alert import Alert, AlertStatus
from app.models.article import Article, FilterStage
from app.models.document import RawDocument
from app.models.enrichment import ArticleAIAnalysis
from app.models.source import Source, SourceStatus
from app.schemas.dashboard import (
    DashboardStats,
    FunnelStats,
    Last24hStats,
    SourceHealthStats,
)

router = APIRouter(prefix="/dashboard", tags=["dashboard"])


def _count(db: Session, model, *filters) -> int:
    """Return a filtered row count for a model."""
    return db.execute(
        select(func.count()).select_from(model).where(*filters)
    ).scalar_one()


@router.get("/stats", response_model=DashboardStats)
def dashboard_stats(db: Session = Depends(get_db)) -> DashboardStats:
    """Return the 3-stage funnel, 24h activity and fleet health in one payload."""
    cutoff = datetime.now(timezone.utc) - timedelta(hours=24)

    # --- Funnel: counts surviving each filter stage -----------------------
    past_a = (FilterStage.b_ner, FilterStage.c_llm, FilterStage.passed_all)
    past_b = (FilterStage.c_llm, FilterStage.passed_all)
    funnel = FunnelStats(
        raw_documents_ingested=_count(db, RawDocument),
        articles_total=_count(db, Article),
        stage_a_keyword_passed=_count(
            db, Article, Article.filter_stage_reached.in_(past_a)
        ),
        stage_b_ner_passed=_count(
            db, Article, Article.filter_stage_reached.in_(past_b)
        ),
        stage_c_llm_passed=_count(
            db, Article, Article.filter_stage_reached == FilterStage.passed_all
        ),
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
    review_queue_by_indication = {
        ind: db.execute(
            select(func.count())
            .select_from(Alert)
            .join(ArticleAIAnalysis, ArticleAIAnalysis.article_id == Alert.article_id)
            .where(
                Alert.status == AlertStatus.pending_review,
                ArticleAIAnalysis.indications.any(ind),
            )
        ).scalar_one()
        for ind in ("MASH", "AUD", "ALD")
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

"""Intelligence analytics (Plan.txt H119 momentum, H120 coverage-quality).

  GET /analytics/momentum          — companies rising / falling by coverage velocity
  GET /analytics/coverage-quality  — live pipeline quality (dedup rate, enrichment %)
"""
from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.database import get_db
from app.dependencies import get_current_user, require_section
from app.models.article import Article, ArticleEntity, ArticleStatus, EntityType
from app.models.enrichment import ArticleAIAnalysis, Priority

# Both routes here (/analytics/momentum, /analytics/coverage-quality) are read by the
# Competitors > Insights tab (src/entities/api.ts entityMomentum / coverageQuality) as well
# as by Intelligence, so the gate is ANY-of. Gated to 'intelligence' alone, a member with
# view.competitors got three silent 403s and an empty Insights tab.
router = APIRouter(
    prefix="/analytics",
    tags=["intel-analytics"],
    dependencies=[Depends(require_section("intelligence", "competitors"))],
)


@router.get("/momentum")
def momentum(
    days: int = Query(default=180, ge=14, le=730),
    limit: int = Query(default=15, ge=1, le=50),
    db: Session = Depends(get_db),
    _user=Depends(get_current_user),
) -> dict:
    """Competitive momentum (H119): coverage velocity per company — recent half
    vs the older half of the window. Momentum is (recent-older)/total in [-1,1]."""
    now = datetime.now(timezone.utc)
    cutoff = now - timedelta(days=days)
    mid = now - timedelta(days=days / 2)

    rows = db.execute(
        select(ArticleEntity.normalized_value, Article.created_at)
        .join(Article, Article.id == ArticleEntity.article_id)
        .where(
            ArticleEntity.entity_type == EntityType.company,
            ArticleEntity.normalized_value.isnot(None),
            Article.created_at >= cutoff,
        )
    ).all()

    recent: dict[str, int] = defaultdict(int)
    older: dict[str, int] = defaultdict(int)
    for name, created in rows:
        (recent if created and created >= mid else older)[name] += 1

    out = []
    for name in set(recent) | set(older):
        r, o = recent[name], older[name]
        total = r + o
        if total < 2:
            continue
        out.append({"name": name, "recent": r, "older": o, "total": total,
                    "momentum": round((r - o) / total, 2)})
    out.sort(key=lambda x: (x["momentum"], x["total"]), reverse=True)
    rising = [x for x in out if x["momentum"] > 0][:limit]
    falling = sorted([x for x in out if x["momentum"] < 0],
                     key=lambda x: (x["momentum"], -x["total"]))[:limit]
    return {"days": days, "rising": rising, "falling": falling}


@router.get("/coverage-quality")
def coverage_quality(
    db: Session = Depends(get_db),
    _user=Depends(get_current_user),
) -> dict:
    """Live coverage-quality metrics (H120): dedup rate, enrichment coverage.

    # scope: internal — a fleet-wide pipeline-HEALTH view (dedup/enrichment/filter
    # rates over the whole Article corpus). The ArticleAIAnalysis counts are ratio
    # numerators against the unscoped Article total, so scoping them alone would
    # corrupt the rates; this is an ops/quality metric, intentionally not tenant-
    # scoped (a reviewed per-endpoint decision — mechanism #1 / r4). /momentum, the
    # other endpoint, reads only ArticleEntity/Article (no scoped model).
    """
    total = db.execute(select(func.count(Article.id))).scalar_one()
    duplicates = db.execute(
        select(func.count(Article.id)).where(Article.duplicate_of.isnot(None))
    ).scalar_one()
    enriched = db.execute(select(func.count(ArticleAIAnalysis.id))).scalar_one()
    high = db.execute(
        select(func.count(ArticleAIAnalysis.id)).where(ArticleAIAnalysis.priority == Priority.high)
    ).scalar_one()
    filtered = db.execute(
        select(func.count(Article.id)).where(Article.status == ArticleStatus.filtered_out)
    ).scalar_one()

    def pct(n: int, d: int) -> float:
        return round(100.0 * n / d, 1) if d else 0.0

    return {
        "total_articles": int(total),
        "duplicates": int(duplicates),
        "dedup_rate": pct(duplicates, total),
        "enriched": int(enriched),
        "enrichment_rate": pct(enriched, total),
        "high_priority": int(high),
        "filtered_out": int(filtered),
        "filter_rate": pct(filtered, total),
    }

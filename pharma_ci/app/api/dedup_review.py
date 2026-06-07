"""Duplicate-cluster review API (Plan.txt C46).

Surfaces the semantic-dedup decisions for human review: each cluster is a primary
article plus the articles collapsed into it (URL / content / semantic level).

  GET /dedup/clusters — recent duplicate clusters, largest first.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.database import get_db
from app.dependencies import get_current_user
from app.models.article import Article

router = APIRouter(prefix="/dedup", tags=["dedup"], dependencies=[Depends(get_current_user)])


def _brief(a: Article | None) -> dict | None:
    if a is None:
        return None
    return {
        "id": str(a.id),
        "title": a.title,
        "url": a.canonical_url or a.url,
        "dedup_level": a.dedup_level.value if a.dedup_level else None,
        "similarity": a.similarity_score,
    }


@router.get("/clusters")
def duplicate_clusters(
    limit: int = Query(default=25, ge=1, le=100),
    db: Session = Depends(get_db),
    _user=Depends(get_current_user),
) -> dict:
    primaries = db.execute(
        select(Article.duplicate_of, func.count())
        .where(Article.duplicate_of.isnot(None))
        .group_by(Article.duplicate_of)
        .order_by(func.count().desc())
        .limit(limit)
    ).all()

    clusters: list[dict] = []
    for pid, cnt in primaries:
        primary = db.get(Article, pid)
        dups = list(
            db.execute(
                select(Article).where(Article.duplicate_of == pid).limit(15)
            ).scalars()
        )
        clusters.append({
            "primary": _brief(primary) or {"id": str(pid), "title": None, "url": None},
            "duplicates": [_brief(d) for d in dups],
            "count": int(cnt),
        })
    return {"clusters": clusters, "cluster_count": len(clusters)}

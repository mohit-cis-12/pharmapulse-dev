"""Sources API — list, inspect, create, update and aggregate stats."""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.database import get_db
from app.dependencies import require_permission
from app.models.source import (
    ScrapingMethod,
    Source,
    SourceCrawlRun,
    SourceStatus,
    SourceType,
)
from app.schemas.source import (
    ScrapeQueuedResponse,
    SourceCreate,
    SourceCrawlRunRead,
    SourceDetail,
    SourceList,
    SourceRead,
    SourceStatsSummary,
    SourceStatusUpdate,
    SourceUpdate,
)

router = APIRouter(prefix="/sources", tags=["sources"])


def _latest_run(db: Session, source_id: uuid.UUID) -> SourceCrawlRun | None:
    """Return the most recently started crawl run for a source."""
    stmt = (
        select(SourceCrawlRun)
        .where(SourceCrawlRun.source_id == source_id)
        .order_by(SourceCrawlRun.started_at.desc().nullslast())
        .limit(1)
    )
    return db.execute(stmt).scalar_one_or_none()


@router.get("", response_model=SourceList)
def list_sources(
    db: Session = Depends(get_db),
    status: SourceStatus | None = Query(default=None),
    source_type: SourceType | None = Query(default=None),
    crawl_batch_group: str | None = Query(default=None),
    scraping_method: ScrapingMethod | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
) -> SourceList:
    """Return a paginated, filterable list of sources."""
    filters = []
    if status is not None:
        filters.append(Source.status == status)
    if source_type is not None:
        filters.append(Source.source_type == source_type)
    if crawl_batch_group is not None:
        filters.append(Source.crawl_batch_group == crawl_batch_group)
    if scraping_method is not None:
        filters.append(Source.scraping_method == scraping_method)

    total = db.execute(
        select(func.count()).select_from(Source).where(*filters)
    ).scalar_one()

    rows = (
        db.execute(
            select(Source)
            .where(*filters)
            .order_by(Source.trust_score.desc(), Source.name)
            .limit(limit)
            .offset(offset)
        )
        .scalars()
        .all()
    )

    return SourceList(
        total=total,
        limit=limit,
        offset=offset,
        items=[SourceRead.model_validate(r) for r in rows],
    )


@router.post(
    "",
    response_model=SourceRead,
    status_code=201,
    dependencies=[Depends(require_permission("config.sources"))],
)
def create_source(body: SourceCreate, db: Session = Depends(get_db)) -> SourceRead:
    """Create a new monitored source."""
    source = Source(**body.model_dump())
    db.add(source)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="A source with this URL already exists")
    db.refresh(source)
    return SourceRead.model_validate(source)


@router.get("/stats/summary", response_model=SourceStatsSummary)
def sources_stats_summary(db: Session = Depends(get_db)) -> SourceStatsSummary:
    """Return aggregate source counts by status, type and crawl batch group."""
    count_by_status = dict(
        db.execute(select(Source.status, func.count()).group_by(Source.status)).all()
    )
    count_by_type = dict(
        db.execute(
            select(Source.source_type, func.count()).group_by(Source.source_type)
        ).all()
    )
    count_by_batch = dict(
        db.execute(
            select(Source.crawl_batch_group, func.count()).group_by(
                Source.crawl_batch_group
            )
        ).all()
    )

    cutoff = datetime.now(timezone.utc) - timedelta(hours=24)
    failed_24h = db.execute(
        select(func.count())
        .select_from(Source)
        .where(Source.status == SourceStatus.failed, Source.updated_at >= cutoff)
    ).scalar_one()

    return SourceStatsSummary(
        count_by_status={
            (k.value if hasattr(k, "value") else str(k)): v
            for k, v in count_by_status.items()
        },
        count_by_type={
            (k.value if hasattr(k, "value") else str(k)): v
            for k, v in count_by_type.items()
        },
        count_by_batch_group={
            (k if k is not None else "unassigned"): v
            for k, v in count_by_batch.items()
        },
        total_active_sources=count_by_status.get(SourceStatus.active, 0),
        sources_failed_last_24h=failed_24h,
    )


@router.get("/{source_id}", response_model=SourceDetail)
def get_source(source_id: uuid.UUID, db: Session = Depends(get_db)) -> SourceDetail:
    """Return a single source together with its latest crawl run."""
    source = db.get(Source, source_id)
    if source is None:
        raise HTTPException(status_code=404, detail="Source not found")

    detail = SourceDetail.model_validate(source)
    run = _latest_run(db, source_id)
    if run is not None:
        detail.latest_crawl_run = SourceCrawlRunRead.model_validate(run)
    return detail


@router.patch(
    "/{source_id}/status",
    response_model=SourceRead,
    dependencies=[Depends(require_permission("config.sources"))],
)
def update_source_status(
    source_id: uuid.UUID,
    payload: SourceStatusUpdate,
    db: Session = Depends(get_db),
) -> SourceRead:
    """Update only the ``status`` field of a source."""
    source = db.get(Source, source_id)
    if source is None:
        raise HTTPException(status_code=404, detail="Source not found")

    source.status = payload.status
    db.commit()
    db.refresh(source)
    return SourceRead.model_validate(source)


@router.patch(
    "/{source_id}",
    response_model=SourceRead,
    dependencies=[Depends(require_permission("config.sources"))],
)
def update_source(
    source_id: uuid.UUID,
    body: SourceUpdate,
    db: Session = Depends(get_db),
) -> SourceRead:
    """Update any editable fields on a source."""
    source = db.get(Source, source_id)
    if source is None:
        raise HTTPException(status_code=404, detail="Source not found")
    for field, value in body.model_dump(exclude_unset=True).items():
        setattr(source, field, value)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="A source with this URL already exists")
    db.refresh(source)
    return SourceRead.model_validate(source)


@router.post(
    "/{source_id}/scrape",
    response_model=ScrapeQueuedResponse,
    dependencies=[Depends(require_permission("config.sources"))],
)
def force_scrape(source_id: uuid.UUID, db: Session = Depends(get_db)) -> ScrapeQueuedResponse:
    """Queue an immediate crawl of this source, bypassing the 30-min schedule."""
    source = db.get(Source, source_id)
    if source is None:
        raise HTTPException(status_code=404, detail="Source not found")
    if source.status == SourceStatus.paused:
        raise HTTPException(status_code=400, detail="Source is paused — activate it first")
    from workers.crawl_tasks import crawl_source  # imported late to avoid circular import at startup
    task = crawl_source.delay(str(source_id))
    return ScrapeQueuedResponse(queued=True, task_id=task.id, source_id=str(source_id))


@router.get("/{source_id}/crawl-runs", response_model=list[SourceCrawlRunRead])
def list_source_crawl_runs(
    source_id: uuid.UUID, db: Session = Depends(get_db)
) -> list[SourceCrawlRunRead]:
    """Return the 20 most recent crawl runs for a source."""
    if db.get(Source, source_id) is None:
        raise HTTPException(status_code=404, detail="Source not found")

    rows = (
        db.execute(
            select(SourceCrawlRun)
            .where(SourceCrawlRun.source_id == source_id)
            .order_by(SourceCrawlRun.started_at.desc().nullslast())
            .limit(20)
        )
        .scalars()
        .all()
    )
    return [SourceCrawlRunRead.model_validate(r) for r in rows]

"""Sources API — list, inspect, create, update and aggregate stats."""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.crypto import CryptoError, encrypt_config
from app.database import get_db
from app.dependencies import get_current_user, require_permission
from app.entitlements import ALL, get_visible_indications
from app.indications import get_enabled_keys
from app.models.source import (
    ScrapingMethod,
    Source,
    SourceCrawlRun,
    SourceStatus,
    SourceType,
)
from app.models.source_feed import SourceFeed
from app.scope_gateway import scope_query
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

# Router-level auth: EVERY route here requires a signed-in user.
#
# The write routes already carry `require_permission("config.sources")`, but the four
# read routes carried nothing — and because there is no global auth middleware in
# app.main (routers are registered with no `dependencies=`), "no dependency" means
# "public". Behind the Cloudflare tunnel that made `GET /sources` an anonymous dump of
# the entire monitoring universe (943 sources: names, URLs, feed_keys, company_mapping)
# plus every per-source config blob, and `GET /{id}/crawl-runs` an anonymous read of
# crawl error text. Putting the dependency on the router — not on each handler — is what
# makes it hold: a route added later is protected by default instead of by memory.
router = APIRouter(
    prefix="/sources",
    tags=["sources"],
    dependencies=[Depends(get_current_user)],
)

#: Columns that are free-form JSON and may carry a per-source credential. Kept in one
#: place so the create and update handlers cannot drift apart on which blobs get
#: encrypted (they must match the fields redacted in `schemas.source.SourceRead`).
_SECRET_CONFIG_FIELDS = ("scrapegraph_config", "auth_config", "custom_headers")


def _encrypt_config_fields(data: dict, source: Source | None = None) -> None:
    """Encrypt the credentials inside any config blob present in ``data``, in place.

    ``source`` supplies the currently-stored blob so a redacted ``__SET__`` value that a
    client round-tripped resolves back to the existing ciphertext instead of wiping it.
    """
    for field in _SECRET_CONFIG_FIELDS:
        if field not in data:
            continue  # not being written — leave the stored value alone
        existing = getattr(source, field, None) if source is not None else None
        try:
            data[field] = encrypt_config(data[field], existing)
        except CryptoError as exc:
            raise HTTPException(
                status_code=500,
                detail=(
                    "ENCRYPTION_KEY is not configured — set it in .env before saving a "
                    "source credential."
                ),
            ) from exc


def _latest_run(db: Session, source_id: uuid.UUID) -> SourceCrawlRun | None:
    """Return the most recently started crawl run for a source."""
    stmt = (
        select(SourceCrawlRun)
        .where(SourceCrawlRun.source_id == source_id)
        .order_by(SourceCrawlRun.started_at.desc().nullslast())
        .limit(1)
    )
    return db.execute(stmt).scalar_one_or_none()


def _feed_keys_for(db: Session, source_id: uuid.UUID, visible) -> list[str]:
    """The indication feeds a source is linked to (enabled ``source_feeds`` rows).

    Narrowed to ``visible``: a restricted member sees which of THEIR feeds a source
    serves, never that it also serves someone else's."""
    stmt = scope_query(
        select(SourceFeed.feed_key).where(
            SourceFeed.source_id == source_id, SourceFeed.enabled.is_(True)
        ),
        "SourceFeed", visible,
    )
    return sorted(db.execute(stmt).scalars().all())


def _feed_keys_bulk(
    db: Session, source_ids: list[uuid.UUID], visible
) -> dict[uuid.UUID, list[str]]:
    """feed_keys for many sources in one query (avoids N+1 on the list endpoint)."""
    if not source_ids:
        return {}
    out: dict[uuid.UUID, list[str]] = {sid: [] for sid in source_ids}
    stmt = scope_query(
        select(SourceFeed.source_id, SourceFeed.feed_key).where(
            SourceFeed.source_id.in_(source_ids), SourceFeed.enabled.is_(True)
        ),
        "SourceFeed", visible,
    )
    for sid, fk in db.execute(stmt).all():
        out.setdefault(sid, []).append(fk)
    return {sid: sorted(v) for sid, v in out.items()}


def _visible_source_ids_subquery(visible):
    """Source ids linked to at least one entitled feed -- the list-endpoint filter.

    Without this the list leaks the whole 900+ source universe; the feed_keys column
    would simply render empty for the ones the caller cannot see."""
    if visible is ALL:
        return None
    return (
        select(SourceFeed.source_id)
        .where(SourceFeed.enabled.is_(True), SourceFeed.feed_key.in_(list(visible)))
        .scalar_subquery()
    )


def _normalize_feed_keys(db: Session, feed_keys: list[str]) -> tuple[list[str], list[str]]:
    """Upper-case + de-dup the requested keys, splitting valid (registered, enabled)
    from unknown. Validation is against the LIVE registry — nothing hardcoded."""
    valid_registry = {k.upper() for k in get_enabled_keys(db)}
    seen: set[str] = set()
    valid: list[str] = []
    unknown: list[str] = []
    for raw in feed_keys:
        k = (raw or "").strip().upper()
        if not k or k in seen:
            continue
        seen.add(k)
        (valid if k in valid_registry else unknown).append(k)
    return valid, unknown


def _sync_source_feeds(db: Session, source_id: uuid.UUID, feed_keys: list[str]) -> None:
    """Make the source's ``source_feeds`` links exactly ``feed_keys``: add missing
    (or re-enable disabled) links, delete the ones no longer wanted. Caller validates
    the keys first. The crawler reads this N:M plane first, so the source then routes
    to every listed feed (``listing_spider._feed_keys_for_source``)."""
    want = set(feed_keys)
    existing = {
        row.feed_key: row
        for row in db.execute(
            select(SourceFeed).where(SourceFeed.source_id == source_id)
        ).scalars()
    }
    for fk in want:
        row = existing.get(fk)
        if row is None:
            db.add(SourceFeed(source_id=source_id, feed_key=fk, enabled=True))
        elif not row.enabled:
            row.enabled = True
    for fk, row in existing.items():
        if fk not in want:
            db.delete(row)


def _mirror_legacy_feed(source: Source, feed_keys: list[str]) -> None:
    """Keep the legacy 1:1 fields in sync with the multi-feed links so older readers
    (and the per-source crawler fallback) still see a feed: ``therapy_areas`` mirrors
    the full set, ``scrapegraph_config.feed_key`` holds the first."""
    source.therapy_areas = feed_keys or None
    cfg = dict(source.scrapegraph_config or {})
    if feed_keys:
        cfg["feed_key"] = feed_keys[0]
    else:
        cfg.pop("feed_key", None)
    source.scrapegraph_config = cfg or None


@router.get("", response_model=SourceList)
def list_sources(
    db: Session = Depends(get_db),
    status: SourceStatus | None = Query(default=None),
    source_type: SourceType | None = Query(default=None),
    crawl_batch_group: str | None = Query(default=None),
    scraping_method: ScrapingMethod | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    visible=Depends(get_visible_indications),
) -> SourceList:
    """Return a paginated, filterable list of sources."""
    filters = []
    visible_ids = _visible_source_ids_subquery(visible)
    if visible_ids is not None:
        filters.append(Source.id.in_(visible_ids))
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

    feeds_by_source = _feed_keys_bulk(db, [r.id for r in rows], visible)
    items = []
    for r in rows:
        read = SourceRead.model_validate(r)
        read.feed_keys = feeds_by_source.get(r.id, [])
        items.append(read)

    return SourceList(total=total, limit=limit, offset=offset, items=items)


@router.post(
    "",
    response_model=SourceRead,
    status_code=201,
    dependencies=[Depends(require_permission("config.sources"))],
)
def create_source(
    body: SourceCreate,
    db: Session = Depends(get_db),
    visible=Depends(get_visible_indications),
) -> SourceRead:
    """Create a new monitored source, optionally linked to one or more indication feeds."""
    data = body.model_dump()
    requested_feeds = data.pop("feed_keys", None)
    _encrypt_config_fields(data)  # no prior row on create → nothing to carry over

    source = Source(**data)
    db.add(source)
    try:
        db.flush()  # assign source.id so we can write the source_feeds links
        if requested_feeds is not None:
            feed_keys, _unknown = _normalize_feed_keys(db, requested_feeds)
            _mirror_legacy_feed(source, feed_keys)
            _sync_source_feeds(db, source.id, feed_keys)
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="A source with this URL already exists")
    db.refresh(source)
    read = SourceRead.model_validate(source)
    read.feed_keys = _feed_keys_for(db, source.id, visible)
    return read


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
def get_source(
    source_id: uuid.UUID,
    db: Session = Depends(get_db),
    visible=Depends(get_visible_indications),
) -> SourceDetail:
    """Return a single source together with its latest crawl run."""
    source = db.get(Source, source_id)
    if source is None:
        raise HTTPException(status_code=404, detail="Source not found")

    feed_keys = _feed_keys_for(db, source_id, visible)
    if visible is not ALL and not feed_keys:
        # Serves no entitled feed -> 404, identical to a missing source (no id oracle).
        raise HTTPException(status_code=404, detail="Source not found")

    detail = SourceDetail.model_validate(source)
    detail.feed_keys = feed_keys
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
    visible=Depends(get_visible_indications),
) -> SourceRead:
    """Update any editable fields on a source."""
    source = db.get(Source, source_id)
    if source is None:
        raise HTTPException(status_code=404, detail="Source not found")
    data = body.model_dump(exclude_unset=True)
    requested_feeds = data.pop("feed_keys", None)
    # Before the scalar fields are applied, while `source` still holds the OLD blobs —
    # that is what a round-tripped `__SET__` resolves against.
    _encrypt_config_fields(data, source)
    for field, value in data.items():
        setattr(source, field, value)
    # Sync the N:M feed links AFTER the scalar fields are applied, so the legacy
    # mirror lands on the just-updated scrapegraph_config (not the old one).
    if requested_feeds is not None:
        feed_keys, _unknown = _normalize_feed_keys(db, requested_feeds)
        _sync_source_feeds(db, source.id, feed_keys)
        _mirror_legacy_feed(source, feed_keys)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="A source with this URL already exists")
    db.refresh(source)
    read = SourceRead.model_validate(source)
    read.feed_keys = _feed_keys_for(db, source.id, visible)
    return read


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

"""Alerts API — list and inspect generated alerts, and nominate new ones."""
from __future__ import annotations

import uuid
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.audit import record as audit_record
from app.agent_context import (
    already_alerted_ids,
    entity_hits_by_article,
    tracked_companies,
)
from app.agent_nominate import TIER_LOG, TIER_REVIEW, Candidate, nominate
from app.database import get_db
from app.dependencies import require_permission, require_section
from app.entitlements import (
    ALL,
    get_visible_indications,
    require_article_visible,
)
from app.models.alert import Alert, AlertStatus, AlertType
from app.models.article import Article
from app.models.article_feed import ArticleFeed
from app.models.enrichment import ArticleAIAnalysis
from app.models.source import Source
from app.models.user import User
from app.schemas.alert import (
    AlertCandidate,
    AlertCandidateList,
    AlertDraftCreate,
    AlertList,
    AlertRead,
)
from app.scope_gateway import scope_clause

#: Safety cap on one scan. A backfill or a re-enrich can dump hundreds of rows into the
#: window at once; that is a load event, not a news event, and it must not become a
#: 500-item response. `cap_reached` tells the caller the list is short for this reason.
_HARD_SCAN_CAP = 500


def _enum_value(v):
    """Enums arrive as the member or the raw string depending on the driver."""
    return getattr(v, "value", v) if v is not None else None


def _day_bucket(published_at: datetime | None, local_today: date, zone: ZoneInfo) -> str:
    """Staleness, in the caller's zone — the label the analyst reads.

    Undated is its own bucket rather than being folded into "older": those rows are a
    measured recall hole, and hiding them inside a staleness label would conceal exactly
    the thing worth surfacing.
    """
    if published_at is None:
        return "undated"
    if published_at.tzinfo is None:
        published_at = published_at.replace(tzinfo=timezone.utc)
    d = published_at.astimezone(zone).date()
    if d == local_today:
        return "today"
    if d == local_today - timedelta(days=1):
        return "yesterday"
    return "older"

router = APIRouter(prefix="/alerts", tags=["alerts"], dependencies=[Depends(require_section("pipeline"))])


@router.get("", response_model=AlertList)
def list_alerts(
    db: Session = Depends(get_db),
    visible=Depends(get_visible_indications),
    status: AlertStatus | None = Query(default=None),
    alert_type: AlertType | None = Query(default=None),
    indication: str | None = Query(
        default=None, description="Filter by AI-tagged indication key"
    ),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
) -> AlertList:
    """Return a paginated, filterable list of alerts, newest first."""
    filters = []
    if status is not None:
        filters.append(Alert.status == status)
    if alert_type is not None:
        filters.append(Alert.alert_type == alert_type)

    count_stmt = select(func.count()).select_from(Alert)
    rows_stmt = select(Alert)
    if indication:
        # Indication lives on the article's AI analysis — join it in.
        join_on = ArticleAIAnalysis.article_id == Alert.article_id
        count_stmt = count_stmt.join(ArticleAIAnalysis, join_on)
        rows_stmt = rows_stmt.join(ArticleAIAnalysis, join_on)
        filters.append(ArticleAIAnalysis.indications.any(indication))

    art_clause = scope_clause("ArticleAIAnalysis", visible)  # gateway rule; None for ALL
    if art_clause is not None:
        # Tenant scope (mechanism #1). Alert.article_id is nullable — rule-engine alerts
        # (monitor hits, catalyst slips, digests) have no source article and no indication
        # column to filter on, so they pass through; article-backed alerts are scoped by the
        # backing analysis via the gateway's content_indications clause, applied through a
        # subquery (NOT a join, to avoid a double-join with the optional `indication` param
        # and to keep the count/rows predicate identical). Appended to `filters`, which both
        # count_stmt and rows_stmt share.
        filters.append(
            or_(
                Alert.article_id.is_(None),
                Alert.article_id.in_(
                    select(ArticleAIAnalysis.article_id).where(art_clause)
                ),
            )
        )

    total = db.execute(count_stmt.where(*filters)).scalar_one()

    rows = (
        db.execute(
            rows_stmt.where(*filters)
            .order_by(Alert.created_at.desc())
            .limit(limit)
            .offset(offset)
        )
        .scalars()
        .all()
    )

    return AlertList(
        total=total,
        limit=limit,
        offset=offset,
        items=[AlertRead.model_validate(r) for r in rows],
    )


@router.post("", response_model=AlertRead, status_code=201)
def create_alert_draft(
    payload: AlertDraftCreate,
    response: Response,
    db: Session = Depends(get_db),
    visible=Depends(get_visible_indications),
    # `content.draft`, NOT `content.review`. Drafting files a `pending_review` row and
    # sends nothing; approving is what sends. Gating this route on `content.review`
    # would have forced the unattended agent to hold approve-and-send rights just to
    # file a draft — see app/permissions.py.
    user: User = Depends(require_permission("content.draft")),
    on_conflict: str = Query(
        default="reject",
        pattern="^(reject|replace)$",
        description="What to do when this article already has an actioned alert.",
    ),
) -> AlertRead:
    """Create an alert draft for an article, ready for a human to review and send.

    This is the missing half of the authoring loop. Before it, **no HTTP route anywhere
    accepted a caller-supplied subject and body**: every Alert was a side effect of
    enrichment, the rule sweep, the digest flush or a workflow run, all of which generate
    their own text from the platform's own templates. So an agent (or an analyst working
    outside the UI) could author a document and had nowhere to put it.

    **Three things are set by the server and never accepted from the caller**, because
    each is a way to turn a drafting call into an unintended mass email:

    * ``alert_type`` is hard-coded to ``real_time``. A ``digest`` alert resolves
      recipients with **no WHERE clause at all** — every recipient of every feed — so
      BC_HRP recipients would receive a MASH alert and vice-versa. That fan-out must not
      be reachable by choosing a field value.
    * ``status`` is ``pending_review``. This route drafts; it never sends. Approval
      remains the send trigger and stays behind ``content.review`` in the review router.
    * ``confidence_threshold_passed`` mirrors the enrichment rule rather than being
      asserted by the caller.

    Recipients are **not** a parameter either: they resolve at send time from the
    article's ``feed_key``. Note that is the scalar CRAWL feed, not ``article_feeds`` and
    not ``content_indications`` — an article crawled under MASH and cross-tagged into
    BC_HRP will email MASH recipients. The response echoes ``feed_key`` so the caller can
    see which list this will hit before anyone approves it.

    Idempotent on ``(article_id, real_time)`` because tool calls get retried: an existing
    ``pending_review`` draft is updated in place (200), and an already-actioned alert is
    a 409 unless ``on_conflict=replace`` — a rejected alert means a human said no, and
    silently re-drafting over that is worse than failing.
    """
    require_article_visible(db, payload.article_id, visible)
    article = db.get(Article, payload.article_id)
    if article is None:
        raise HTTPException(status_code=404, detail="Article not found")

    existing = db.execute(
        select(Alert).where(
            Alert.article_id == payload.article_id,
            Alert.alert_type == AlertType.real_time,
        )
    ).scalars().first()

    if existing is not None and existing.status != AlertStatus.pending_review:
        if on_conflict != "replace":
            raise HTTPException(
                status_code=409,
                detail=(
                    f"Article already has a {existing.status.value} real-time alert. "
                    "Pass on_conflict=replace to overwrite it — but note that a "
                    "'rejected' alert means a human explicitly declined this story."
                ),
            )

    analysis = db.execute(
        select(ArticleAIAnalysis).where(
            ArticleAIAnalysis.article_id == payload.article_id
        )
    ).scalars().first()
    confident = float(getattr(analysis, "confidence_score", 0) or 0) >= 0.7

    alert = existing or Alert(article_id=payload.article_id)
    alert.alert_type = AlertType.real_time     # never caller-supplied
    alert.status = AlertStatus.pending_review  # this route drafts, it does not send
    alert.subject = payload.subject[:512]      # the Text column will not truncate
    alert.body_text = payload.body_text
    alert.body_html = payload.body_html
    alert.confidence_threshold_passed = confident
    if existing is None:
        db.add(alert)
    else:
        response.status_code = 200

    audit_record(
        db, user, "alert.draft.create",
        target=str(payload.article_id),
        detail=(payload.notes or payload.subject)[:2000],
    )
    db.commit()
    db.refresh(alert)
    return AlertRead.model_validate(alert)


@router.get("/candidates", response_model=AlertCandidateList)
def list_alert_candidates(
    db: Session = Depends(get_db),
    visible=Depends(get_visible_indications),
    feed_key: str = Query(..., description="Indication key, e.g. BC_HRP"),
    tz: str = Query(default="Asia/Kolkata", description="IANA zone for the day label"),
    lookback_hours: int = Query(default=26, ge=1, le=168),
    # A busy day reaches ~80 readable items, so the ceiling has to be able to hold a
    # whole day: the reading-list caller asks for everything, not a top-N.
    limit: int = Query(default=20, ge=1, le=200),
    include_review: bool = Query(default=True, description="Include REVIEW-tier items"),
    include_log: bool = Query(
        default=False,
        description="Include everything considered and passed over. Large; for audit.",
    ),
    content_only: bool = Query(
        default=True,
        description=(
            "Keep only rows an analyst would actually read. Surfacing-only rows "
            "(is_content = false) are about half the table and are not news."
        ),
    ),
) -> AlertCandidateList:
    """What has become alert-worthy since the last look, and *why*.

    The single call the autonomous lane polls. Usually returns nothing, cheaply — that
    is the expected outcome roughly 99 % of the time at the measured base rate.

    **The scan is a watermark, not a day filter, and that is deliberate.** Asking for
    "articles published on the 3rd" loses most of the news, for three measured reasons
    (``DOCS/mcp-server-plan/autoalert/A1-GROUND-TRUTH.md`` §2):

    * the date filter keys on ``COALESCE(event_date, published_at)`` and a row with no
      parsed publish date fails **both** bounds — it is not today, not yesterday, not
      any day, forever;
    * BC_HRP ingestion latency is **p50 8.4 h, p90 22.5 h**, so a story published at
      22:00 on the 3rd is routinely not in the database until the 4th — invisible to a
      poll on the 3rd *and* to one on the 4th;
    * an item enriched at 23:50 local falls outside both days' windows and vanishes.

    So the window is ``scraped_at >= now - lookback_hours``, and ``local_date`` is a
    **label** for the document plus a staleness bucket per item. The default 26 h
    overlaps deliberately: because suppression is server-side and durable, re-seeing an
    item is free, and a missed run self-heals on the next poll with no operator action.

    Tenant-scoped: the caller's entitlement filters the underlying analysis rows, and an
    unentitled ``feed_key`` returns an empty result rather than an existence oracle.
    """
    try:
        zone = ZoneInfo(tz)
    except Exception:  # noqa: BLE001 — unknown zone is a client error, not a 500
        raise HTTPException(status_code=422, detail=f"Unknown IANA time zone: {tz!r}")

    now = datetime.now(timezone.utc)
    since = now - timedelta(hours=lookback_hours)
    local_today = now.astimezone(zone).date()

    conds = [ArticleFeed.feed_key == feed_key, Article.scraped_at >= since]
    clause = scope_clause("ArticleAIAnalysis", visible)
    if clause is not None:
        conds.append(clause)

    rows = db.execute(
        # Source is outer-joined for its display name only. Same precedence the feed
        # uses — Source.name, falling back to the article's own publisher string.
        select(Article, ArticleFeed, ArticleAIAnalysis, Source.name)
        .join(ArticleFeed, ArticleFeed.article_id == Article.id)
        .outerjoin(ArticleAIAnalysis, ArticleAIAnalysis.article_id == Article.id)
        .outerjoin(Source, Source.id == Article.source_id)
        .where(*conds)
        .order_by(Article.scraped_at.desc())
        .limit(_HARD_SCAN_CAP + 1)
    ).all()
    cap_reached = len(rows) > _HARD_SCAN_CAP
    rows = rows[:_HARD_SCAN_CAP]

    # Batch-load the context the decision needs — three queries for the whole scan, not
    # three per row. Suppression is what makes the overlapping lookback window safe; the
    # tracked-company hits are what let the competitive nominators fire at all.
    article_ids = [r[0].id for r in rows]
    alerted = already_alerted_ids(db, article_ids)
    tracked = tracked_companies(db, feed_key)
    hits_by_article = entity_hits_by_article(db, article_ids, tracked)

    counts: dict[str, int] = {"auto": 0, "review": 0, "log": 0}
    out: list[AlertCandidate] = []
    excluded_non_content = 0

    for article, membership, analysis, source_name in rows:
        if _enum_value(article.status) in ("filtered_out", "duplicate"):
            continue
        # Surfacing-only rows carry no article an analyst could write about. They are
        # dropped before nomination so they cannot inflate the tier counts either — but
        # the total is reported, because on this data it is about half the scan.
        if content_only and not bool(getattr(membership, "is_content", False)):
            excluded_non_content += 1
            continue
        cand = Candidate(
            article_id=str(article.id),
            feed_key=feed_key,
            title=article.title,
            event_type=(analysis.event_type if analysis else None),
            priority_score=int(getattr(analysis, "priority_score", 0) or 0),
            source_tier=int(getattr(article, "source_tier", 3) or 3),
            is_content=bool(getattr(membership, "is_content", False)),
            published_at=article.published_at,
            scraped_at=article.scraped_at,
            already_alerted=article.id in alerted,
            tracked_entity_hits=hits_by_article.get(article.id, ()),
        )
        v = nominate(cand, now=now)
        counts[v.tier] = counts.get(v.tier, 0) + 1

        if v.tier == TIER_LOG and not include_log:
            continue
        if v.tier == TIER_REVIEW and not include_review:
            continue

        out.append(AlertCandidate(
            article_id=article.id,
            title=article.title,
            url=article.url,
            feed_key=feed_key,
            tier=v.tier,
            nominators=v.nominators,
            reasons=v.reasons,
            blockers=v.blockers,
            vetoes=v.vetoes,
            explain=v.explain(),
            event_type=cand.event_type,
            priority_score=cand.priority_score,
            # Same precedence the feed itself uses (app/api/feed.py) so the agent reads
            # the same "so what" line the analyst sees on screen.
            so_what=(
                (analysis.competitive_implications or analysis.business_impact)
                if analysis else None
            ),
            source=source_name or getattr(article, "publisher", None),
            source_tier=cand.source_tier,
            is_content=cand.is_content,
            already_alerted=cand.already_alerted,
            published_at=article.published_at,
            scraped_at=article.scraped_at,
            day_bucket=_day_bucket(article.published_at, local_today, zone),
        ))

    # AUTO first — the rare rows are the ones worth reading. Within a tier the band orders
    # them (it replaced materiality as the importance signal), then recency, so the list is
    # stable rather than arbitrary among equals.
    _ORDER = {"auto": 0, "review": 1, "log": 2}
    out.sort(key=lambda c: (
        _ORDER.get(c.tier, 9),
        -c.priority_score,
        -(c.published_at.timestamp() if c.published_at else 0),
    ))

    return AlertCandidateList(
        feed_key=feed_key,
        local_date=local_today,
        tz=tz,
        since=since,
        scanned=len(rows),
        counts=counts,
        excluded_non_content=excluded_non_content,
        candidates=out[:limit],
        cap_reached=cap_reached,
    )


@router.get("/{alert_id}", response_model=AlertRead)
def get_alert(
    alert_id: uuid.UUID,
    db: Session = Depends(get_db),
    visible=Depends(get_visible_indications),
) -> AlertRead:
    """Return a single alert. Scoped: a tenant user may read an article-backed alert
    only if the backing analysis's content_indications overlaps its entitlement — a
    miss returns 404 (not 403) so the endpoint is not an alert-id existence oracle.
    Article-less rule-engine alerts pass through, consistent with list_alerts. No-op
    for platform-internal/admin (``visible is ALL``)."""
    alert = db.get(Alert, alert_id)
    if alert is None:
        raise HTTPException(status_code=404, detail="Alert not found")
    if visible is not ALL and alert.article_id is not None:
        tags = db.execute(
            select(ArticleAIAnalysis.content_indications).where(
                ArticleAIAnalysis.article_id == alert.article_id
            )
        ).scalar_one_or_none()
        if not (set(tags or []) & set(visible)):
            raise HTTPException(status_code=404, detail="Alert not found")
    return AlertRead.model_validate(alert)

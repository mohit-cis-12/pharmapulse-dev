"""Feed API — the reader-facing news experience.

A "feed" is, for now, one indication (MASH / AUD / ALD). Each feed lists the
enriched articles the AI tagged for that indication, newest first. This powers
the Home screen and the per-feed news list.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app import membership
from app.database import get_db
from app.dependencies import require_section
from app.entitlements import ALL, get_visible_indications, require_indication_visible
from app.indications import all_areas, is_valid_feed
from app.models.alert import Alert, AlertStatus
from app.models.article import Article, ArticleStatus
from app.models.enrichment import ArticleAIAnalysis, Priority
from app.materiality import FEED_CATEGORY_VALUES
from app import trial_change_feed
from app.live import feed as live_feed
from app.models.feed_view import FeedMute, FeedView
from app.models.source import Source
from app.schemas.feed import (
    FeedHome,
    FeedNewsItem,
    FeedNewsList,
    FeedSummary,
    RelatedArticle,
)

router = APIRouter(prefix="/feed", tags=["feed"], dependencies=[Depends(require_section("news"))])

# The feed sorts and dates on this: the true development date, falling back to
# publish then scrape time. Sort key == display key, which is what kills the
# "backdated / out-of-order" symptom.
# Rank/recency key = TRUE publish date only (NOT scraped_at) — an undated item must
# not sort as fresh; it sinks to the bottom (NULLS LAST) and is excluded from windowed views.
_EVENT_DATE = func.coalesce(Article.event_date, Article.published_at)


def resolve_view(db: Session, feed_key: str, view_id: str | None) -> tuple[FeedView | None, dict]:
    """Return (view, criteria) for a feed — the requested view, else the default.

    A missing/blank view_id resolves to the feed's default view; if no views
    exist at all (fresh DB before seed), criteria is empty (= show everything).
    """
    view: FeedView | None = None
    if view_id:
        view = db.execute(
            select(FeedView).where(
                FeedView.id == view_id, FeedView.feed_key == feed_key
            )
        ).scalar_one_or_none()
    if view is None:
        view = db.execute(
            select(FeedView)
            .where(FeedView.feed_key == feed_key, FeedView.is_default.is_(True))
            .order_by(FeedView.position.asc())
        ).scalars().first()
    return view, (view.criteria if view and view.criteria else {})


def _criteria_conditions(criteria: dict) -> list:
    """Translate a view's criteria doc into SQLAlchemy WHERE conditions."""
    conds: list = []
    if not criteria:
        return conds
    cts = criteria.get("content_types")
    if cts:
        conds.append(Article.content_type.in_(cts))
    ets = criteria.get("event_types")
    if ets:
        conds.append(ArticleAIAnalysis.event_type.in_(ets))
    tiers = criteria.get("source_tiers")
    if tiers:
        conds.append(Article.source_tier.in_(tiers))
    prios = criteria.get("priority")
    if prios:
        conds.append(ArticleAIAnalysis.priority.in_(prios))
    # `min_materiality` is deliberately no longer honoured: the 0-100 score it filtered on is
    # gone. A stored view may still carry the key (the criteria doc is free-form JSONB), so it is
    # ignored rather than rejected — silently dropping rows against a score nothing writes any
    # more would empty a saved lens with no explanation. Filter on `priority` instead.
    if criteria.get("exclude_mention_only"):
        # null and true pass; only an explicit False (mention-only) is dropped.
        conds.append(ArticleAIAnalysis.subject_match.isnot(False))
    if criteria.get("hide_undated"):
        conds.append(Article.published_at.isnot(None))
    rec = criteria.get("recency_hours")
    if rec:
        cutoff = datetime.now(timezone.utc) - timedelta(hours=int(rec))
        conds.append(_EVENT_DATE >= cutoff)
    return conds


def _mute_conditions(db: Session, feed_key: str) -> list:
    """WHERE conditions implementing the muted shelf for a feed."""
    mutes = db.execute(
        select(FeedMute.target_kind, FeedMute.target_value).where(
            FeedMute.feed_key == feed_key
        )
    ).all()
    conds: list = []
    article_ids = [v for k, v in mutes if k == "article"]
    event_types = [v for k, v in mutes if k == "event_type"]
    sources = [v for k, v in mutes if k == "source"]
    if article_ids:
        conds.append(~Article.id.in_(article_ids))
    if event_types:
        conds.append(
            or_(
                ArticleAIAnalysis.event_type.is_(None),
                ~ArticleAIAnalysis.event_type.in_(event_types),
            )
        )
    if sources:
        conds.append(
            or_(Article.publisher.is_(None), ~Article.publisher.in_(sources))
        )
    return conds

# The home-screen feed SET is registry-driven (P1 indication-agnostic): every ENABLED
# therapy area gets a card, so onboarding a new indication surfaces it with no deploy.
# This dict supplies only the curated (label, description) for the seeded defaults — a
# newly-onboarded indication gets a generated card from its registry label
# (``_feed_label_desc``). Keyed by indication key.
_CURATED_FEED: dict[str, tuple[str, str]] = {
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


def _feed_label_desc(ta) -> tuple[str, str]:
    """(label, description) for a therapy-area feed card — curated for the seeded
    defaults, generated from the registry label for any newly-onboarded indication."""
    curated = _CURATED_FEED.get(ta.key)
    if curated:
        return curated
    return (
        f"{ta.label} Intelligence",
        f"{ta.label} — regulatory actions, clinical readouts, pipeline moves and "
        "the competitive landscape.",
    )

def _alert_exists(feed_key: str):
    """The red "Alert" chip predicate, scoped three ways.

    It used to be a bare ``EXISTS(alerts WHERE article_id = …)`` — no origin, no feed, no status.
    Three consequences, all live: a REJECTED alert kept the chip forever (rejection is a status
    flip and nothing ever deletes an Alert row); the daily digest, which anchors itself to an
    arbitrary article, and the workflow fan-out both lit innocent cards; and an alert raised for
    one feed lit the article in every other feed it belonged to. So the analyst could not tell
    whether a red chip came from a box they ticked. Now it means exactly that.
    """
    return (
        select(Alert.id)
        .where(
            Alert.article_id == Article.id,
            Alert.origin == "criteria",
            Alert.feed_key == feed_key,
            Alert.status != AlertStatus.rejected,
        )
        .exists()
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
    # The "so-what": prefer the explicit competitive read, then business impact.
    so_what = analysis.competitive_implications or analysis.business_impact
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
        indication_source=getattr(analysis, "indication_source", None),
        indication_confidence=getattr(analysis, "indication_confidence", None),
        companies=analysis.companies,
        products=analysis.products,
        source_name=display_source,
        url=article.canonical_url or article.url,
        published_at=article.published_at,
        scraped_at=article.scraped_at,
        event_date=article.event_date or article.published_at or article.scraped_at,
        content_type=article.content_type,
        feed_category=article.feed_category or "news",
        source_tier=article.source_tier,
        so_what=so_what,
        subject_match=analysis.subject_match,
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


def _trial_change_sidecars_for_page(db: Session, articles: list) -> dict:
    """``{article_id: TrialChangeSidecar}`` for the trial-update articles on a feed
    page, matched by the trial's NCT id parsed from the article URL.

    The feed already captures CT.gov trial updates as articles; this attaches the
    exact version-to-version change (the most-recent material version bump) to the
    SAME item — no separate feed rows. One query for the whole page."""
    nct_by_article: dict = {}
    for a in articles:
        if a.content_type == "trial_update":
            nct = trial_change_feed.extract_nct(a.canonical_url, a.url)
            if nct:
                nct_by_article[a.id] = nct
    if not nct_by_article:
        return {}
    sidecars = trial_change_feed.sidecars_for_ncts(db, list(nct_by_article.values()))
    return {
        aid: sidecars[nct]
        for aid, nct in nct_by_article.items()
        if nct in sidecars
    }


def _event_capture_sidecars_for_page(db: Session, articles: list) -> dict:
    """``{article_id: EventCaptureSidecar}`` for shipped CI Scientists Live items on
    the page — hero slide + top Q&A + metrics from the captured call, inline (09 §6)."""
    ids = [a.id for a in articles if a.content_type == "event_capture"]
    if not ids:
        return {}
    return live_feed.sidecars_for_articles(db, ids)


def _feed_rows(
    db: Session,
    indication: str,
    *,
    search: str | None = None,
    priority: Priority | None = None,
    event_type: str | None = None,
    categories: list[str] | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    criteria: dict | None = None,
    limit: int = 50,
    offset: int = 0,
) -> tuple[int, list[FeedNewsItem]]:
    """Return (total, items) of enriched articles for one indication feed.

    ``criteria`` is the active view's tick-criteria doc (content types, event
    types, source tiers, priority, min materiality, recency, hide-undated,
    exclude-mention-only). Combined with the muted shelf, it decides what shows;
    rows are ordered newest-first by the true event date.
    """
    # Feed membership (P2 B2 read-switch): flag-OFF reads the scalar Article.feed_key (the
    # surfacing feed, keyword-rule-tagged at fetch — byte-identical to today); flag-ON reads the
    # authoritative article_feeds plane so an article shows in EVERY feed it is a member of.
    # filtered_out = relevance-gated; duplicate = a semantic-dedup copy of an earlier story —
    # both are hidden so the feed shows each story once.
    conditions = [
        membership.feed_membership_clause(Article, indication),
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
    # Reader-facing category buckets (Press&PR / Regulatory / Science / Conferences
    # leaves). Multi-select: the feed shows an item in ANY selected bucket (OR),
    # AND-combined with priority/date/search/lens. An unclassified item has a NULL
    # feed_category which counts as the 'news' bucket, so selecting 'News' never
    # hides it — the filter only ever drops buckets the reader explicitly dropped.
    if categories:
        cat_cond = Article.feed_category.in_(categories)
        if "news" in categories:
            cat_cond = or_(cat_cond, Article.feed_category.is_(None))
        conditions.append(cat_cond)
    # Absolute date-range window on the true event date — the same key the feed
    # sorts and displays on, so the range matches the date shown on each row. This
    # is the reader-facing sibling of a view's relative ``recency_hours``; an
    # undated item (no event/publish date) has a NULL key and falls outside any
    # range, exactly as it is excluded from the recency window. ``date_to`` is
    # inclusive of the whole day (``< next-day midnight``). Both bounds are read as
    # UTC, matching how every stored timestamp is kept.
    if date_from is not None:
        start = datetime(date_from.year, date_from.month, date_from.day, tzinfo=timezone.utc)
        conditions.append(_EVENT_DATE >= start)
    if date_to is not None:
        end = datetime(date_to.year, date_to.month, date_to.day, tzinfo=timezone.utc) + timedelta(days=1)
        conditions.append(_EVENT_DATE < end)
    # Active view's tick-criteria + the muted shelf.
    conditions.extend(_criteria_conditions(criteria or {}))
    conditions.extend(_mute_conditions(db, indication))

    total = db.execute(
        select(func.count())
        .select_from(Article)
        .join(ArticleAIAnalysis, ArticleAIAnalysis.article_id == Article.id)
        .where(*conditions)
    ).scalar_one()

    rows = db.execute(
        select(Article, ArticleAIAnalysis, Source.name, _alert_exists(indication))
        .join(ArticleAIAnalysis, ArticleAIAnalysis.article_id == Article.id)
        .outerjoin(Source, Source.id == Article.source_id)
        .where(*conditions)
        # Article.id is a TIEBREAKER, not a preference. _EVENT_DATE is a date and ties
        # are dense — hundreds of rows can share one day — so ordering by it alone leaves
        # the order of tied rows undefined. Postgres is then free to resolve those ties
        # differently for `LIMIT 100` (top-N heapsort) than for `OFFSET 100 LIMIT 100`
        # (full sort), which makes paging lossy: page 2 repeats rows page 1 already
        # showed, and the rows it displaced are unreachable at ANY offset. Measured on
        # staging before this line: BC_HRP pages 1 and 2 shared 5 of 200 rows, so 5 real
        # articles could not be reached by paging at all. A unique trailing key makes the
        # total order deterministic and every row reachable exactly once.
        .order_by(_EVENT_DATE.desc().nullslast(), Article.id.desc())
        .limit(limit)
        .offset(offset)
    ).all()

    page_articles = [a for a, _an, _src, _al in rows]
    dup_map = duplicates_for(db, [a.id for a in page_articles])
    # Attach the CT.gov version-to-version diff to the trial-update items the feed
    # already captured (matched by NCT) — inline, no separate rows.
    tc_map = _trial_change_sidecars_for_page(db, page_articles)
    ec_map = _event_capture_sidecars_for_page(db, page_articles)
    items = []
    for a, an, src, al in rows:
        item = _row_to_item(a, an, src, bool(al), dup_map.get(a.id, []))
        item.trial_change = tc_map.get(a.id)
        item.event_capture = ec_map.get(a.id)
        items.append(item)
    return total, items


@router.get("/home", response_model=FeedHome)
def feed_home(
    db: Session = Depends(get_db),
    visible=Depends(get_visible_indications),
) -> FeedHome:
    """Home screen — one card per indication feed with its latest items.

    Tenant-scoped (mechanism #1): only the feeds (indications) the caller is entitled
    to are shown. No-op for platform-internal/admin (``visible is ALL``). The feed set
    is registry-driven — a newly-enabled therapy area appears here with no deploy."""
    feeds: list[FeedSummary] = []
    for ta in all_areas(db, enabled_only=True):
        indication = ta.key
        if visible is not ALL and indication not in visible:
            continue
        label, description = _feed_label_desc(ta)
        _view, criteria = resolve_view(db, indication, None)
        total, items = _feed_rows(db, indication, criteria=criteria, limit=4)
        alert_count = sum(1 for it in items if it.is_alert)
        # alert_count over the whole feed, not just the preview slice:
        alert_total = db.execute(
            select(func.count())
            .select_from(Alert)
            .join(Article, Article.id == Alert.article_id)
            .where(
                membership.feed_membership_clause(Article, indication),
                # The SAME predicate as the card chip. This is a second, independently written
                # query, so it drifted from the chip once already.
                Alert.origin == "criteria",
                Alert.feed_key == indication,
                Alert.status != AlertStatus.rejected,
            )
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
    visible=Depends(get_visible_indications),
    search: str | None = Query(default=None),
    priority: Priority | None = Query(default=None),
    event_type: str | None = Query(default=None),
    categories: str | None = Query(
        default=None,
        description="Comma-separated feed-category buckets to include (news, "
        "company_pr, newswire, regulatory, filing, pubmed, clinical_trial, "
        "conference). Omit for all. Unknown values are ignored.",
    ),
    date_from: date | None = Query(
        default=None, description="Only items on/after this date (YYYY-MM-DD, inclusive)"
    ),
    date_to: date | None = Query(
        default=None, description="Only items on/before this date (YYYY-MM-DD, inclusive)"
    ),
    view: str | None = Query(default=None, description="FeedView id; default if omitted"),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
) -> FeedNewsList:
    """Full paginated news list for one indication feed, through the active view.

    Tenant-scoped (mechanism #1): a tenant may only open a feed (indication) it is
    entitled to — an unentitled key 404s identically to an unknown feed."""
    key = indication.upper()
    if not is_valid_feed(db, key):   # registry-driven (was: key in the hardcoded dict)
        raise HTTPException(status_code=404, detail=f"Unknown feed: {indication}")
    require_indication_visible(visible, key, f"Unknown feed: {indication}")
    ta = next((a for a in all_areas(db, enabled_only=True) if a.key == key), None)
    label, description = _feed_label_desc(ta) if ta else (f"{key} Intelligence", key)
    _view, criteria = resolve_view(db, key, view)
    # Parse + validate the category multi-select: split on comma, keep only known
    # buckets. An empty/all-unknown selection means "no category filter" (all).
    cat_list: list[str] | None = None
    if categories:
        valid = set(FEED_CATEGORY_VALUES)
        cat_list = [c for c in (s.strip() for s in categories.split(",")) if c in valid]
        cat_list = cat_list or None
    total, items = _feed_rows(
        db, key, search=search, priority=priority, event_type=event_type,
        categories=cat_list, date_from=date_from, date_to=date_to,
        criteria=criteria, limit=limit, offset=offset,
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

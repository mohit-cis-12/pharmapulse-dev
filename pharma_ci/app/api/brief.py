"""Morning Brief — "what changed since you last logged in".

Composes a per-user landing digest from the engines already in place:
new high-priority coverage, fresh change-signals, upcoming catalysts and the
review backlog. The window is the user's *previous* login (set in the auth flow),
falling back to the last 7 days on first use.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import func, select

from app import membership
from sqlalchemy.orm import Session

from app.database import get_db
from app.dependencies import get_current_user, require_section
from app.entitlements import ALL, get_visible_indications
from app.models.alert import Alert, AlertStatus
from app.models.article import Article
from app.models.enrichment import ArticleAIAnalysis, Priority
from app.models.intelligence import Catalyst, LandscapeTrial, Signal
from app.models.source import Source
from app.models.user import User
from app.scope_gateway import scope_clause
from app.sponsor_class import ACADEMIC, is_industry_sponsor, is_noncommercial

router = APIRouter(prefix="/me", tags=["brief"], dependencies=[Depends(require_section("brief"))])

_FALLBACK_DAYS = 7
_CATALYST_HORIZON_DAYS = 14
# Minimum window the brief always covers, so logging in twice in a morning
# doesn't shrink "since last login" to nothing and hide a real backlog.
_LOOKBACK_FLOOR_HOURS = 72
# Over-fetch factor for the signal list: signals are clustered + re-ranked in
# Python (industry first), so we pull a wider window than the 8 shown.
_SIGNAL_FETCH = 64
_SIGNAL_LIMIT = 8


def _brief_since(user, now: datetime) -> datetime:
    """Window start: the previous login, but never more recent than the lookback
    floor (first-ever login falls back to the longer default window)."""
    if user.previous_login_at is None:
        return now - timedelta(days=_FALLBACK_DAYS)
    return min(user.previous_login_at, now - timedelta(hours=_LOOKBACK_FLOOR_HOURS))


def _first_indication(an, visible, content_keys=None) -> str | None:
    """The article's primary indication — its ABOUT-NESS (content membership) when classified, else
    the feed-stamped value (NULL → fall back, [] → off-topic → None). Value-scoped: for a tenant,
    the first ENTITLED indication (a co-occurring unentitled one that rode in on an overlapping
    article is not surfaced). No-op for ALL. ``content_keys`` = the article's is_content membership
    (B4-pre2); when given + classified, the primary is the first CONTENT indication (not a surfacing
    feed that merely sorts earlier). Behavior-neutral pre-expansion (content_keys == content_indications)."""
    if an is None:
        return None
    if content_keys is not None and an.content_indications is not None:
        eff = content_keys
    else:
        eff = an.content_indications if an.content_indications is not None else an.indications
    if not eff:
        return None
    if visible is ALL:
        return eff[0]
    for i in eff:
        if i in visible:
            return i
    return None


def _signal_cluster_key(s: Signal) -> str:
    """Near-duplicate grouping key: same change-type about the same asset/entity
    (e.g. four 'Threat to semaglutide' rows) collapse into one cluster."""
    ent = (s.asset or s.entity_value or s.title or "").strip().lower()
    return f"{s.signal_type}:{ent}"


def _signal_industry(db: Session, s: Signal, cache: dict[str, bool]) -> bool:
    """Sponsor-class for a signal, reusing the landscape heuristic
    (``app.sponsor_class``). False only when the signal's org/asset is
    *positively* academic/government/financial; unknown → True so nothing
    material is ever hidden."""
    name = (s.entity_value or "").strip()
    # The named org (competitor / company / sponsor) looks academic.
    if name and is_noncommercial(name):
        return False
    # Molecule/product signals: classify by the asset's trial sponsors exactly
    # as landscape._build_assets does (industry sponsors first, lead decides).
    if (s.entity_type or "") in ("molecule", "product") and name:
        key = name.lower()
        if key not in cache:
            # scope: internal — a market-wide sponsor-class lookup (industry vs
            # academic) over an asset's trials; derives a bool, exposes no trial
            # rows, so intentionally not tenant-scoped (cf. position_watch._rival_pos).
            sponsors = list(db.execute(
                select(LandscapeTrial.sponsor_raw)
                .where(LandscapeTrial.asset_norm == key)
                .where(LandscapeTrial.sponsor_raw.isnot(None))
                .distinct()
            ).scalars())
            ordered = sorted(sponsors, key=lambda x: (ACADEMIC.search(x or "") is not None, x))
            # No landscape record → unknown → industry (never hide).
            cache[key] = is_industry_sponsor(ordered) if ordered else True
        return cache[key]
    return True


def _ranked_signal_clusters(db: Session, sig_rows: list[Signal]) -> list[dict]:
    """Collapse near-duplicate signals and rank: industry desc, score desc,
    recency desc. Each cluster keeps its best member as the visible head."""
    cache: dict[str, bool] = {}
    clusters: dict[str, dict] = {}
    for s in sig_rows:
        ind = _signal_industry(db, s, cache)
        key = _signal_cluster_key(s)
        cl = clusters.get(key)
        if cl is None:
            clusters[key] = {"head": s, "industry": ind, "size": 1, "key": key}
            continue
        cl["size"] += 1
        # Head = best member by the same global rule (industry > score > recency),
        # so one industry member keeps a mixed cluster out of the academic fold.
        head = cl["head"]
        if (ind, s.score or 0.0, s.detected_at or datetime.min.replace(tzinfo=timezone.utc)) > (
            cl["industry"], head.score or 0.0,
            head.detected_at or datetime.min.replace(tzinfo=timezone.utc),
        ):
            cl["head"], cl["industry"] = s, ind
    out = list(clusters.values())
    out.sort(
        key=lambda c: (
            c["industry"],
            c["head"].score or 0.0,
            c["head"].detected_at or datetime.min.replace(tzinfo=timezone.utc),
        ),
        reverse=True,
    )
    return out


class BriefArticle(BaseModel):
    id: str
    title: str | None
    url: str | None
    source_name: str | None
    event_type: str | None
    indication: str | None
    created_at: datetime | None


class BriefSignal(BaseModel):
    title: str
    why: str | None
    signal_type: str
    score: float
    url: str | None
    # Ranking metadata (D1): sponsor-class + near-duplicate collapse. Additive,
    # defaulted, so older clients/payloads stay compatible.
    industry: bool = True
    cluster_key: str | None = None
    cluster_size: int = 1


class BriefCatalyst(BaseModel):
    event_date: str
    title: str
    catalyst_type: str
    company: str | None
    indication: str | None


class MorningBrief(BaseModel):
    since: datetime
    is_first_login: bool
    pending_review: int
    counts: dict[str, int]
    new_articles: list[BriefArticle]
    new_signals: list[BriefSignal]
    upcoming_catalysts: list[BriefCatalyst]
    # D1: academic/non-industry signal clusters live behind a toggle in the UI.
    academic_count: int = 0
    academic_items: list[BriefSignal] = []


@router.get("/brief", response_model=MorningBrief)
def morning_brief(
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
    visible=Depends(get_visible_indications),
) -> MorningBrief:
    now = datetime.now(timezone.utc)
    since = _brief_since(user, now)
    is_first = user.previous_login_at is None
    # Tenant scope (mechanism #1): the article-derived sections (high-priority coverage)
    # are filtered to the caller's entitlement. Signals/catalysts are not gateway-scoped
    # models. No-op for ALL.
    art_clause = scope_clause("ArticleAIAnalysis", visible)

    # New high-priority coverage since last login.
    art_stmt = (
        select(Article, ArticleAIAnalysis, Source.name)
        .join(ArticleAIAnalysis, ArticleAIAnalysis.article_id == Article.id)
        .join(Source, Source.id == Article.source_id, isouter=True)
        .where(Article.created_at >= since)
        .where(ArticleAIAnalysis.priority == Priority.high)
    )
    if art_clause is not None:
        art_stmt = art_stmt.where(art_clause)
    art_rows = db.execute(
        art_stmt.order_by(Article.created_at.desc()).limit(10)
    ).all()
    _content_by_id = membership.content_feed_keys_bulk(db, [a.id for a, _an, _src in art_rows])
    new_articles = [
        BriefArticle(
            id=str(a.id),
            title=a.title,
            url=a.canonical_url or a.url,
            source_name=src or a.publisher,
            event_type=an.event_type if an else None,
            indication=_first_indication(an, visible, _content_by_id.get(str(a.id), [])),
            created_at=a.created_at,
        )
        for a, an, src in art_rows
    ]
    high_total_stmt = (
        select(func.count(Article.id))
        .join(ArticleAIAnalysis, ArticleAIAnalysis.article_id == Article.id)
        .where(Article.created_at >= since, ArticleAIAnalysis.priority == Priority.high)
    )
    if art_clause is not None:
        high_total_stmt = high_total_stmt.where(art_clause)
    high_total = db.execute(high_total_stmt).scalar_one()

    # Fresh signals since last login — industry-material first (D1). Near-identical
    # rows (same change-type about the same asset) collapse into one cluster; the
    # academic/non-industry remainder ships separately behind a UI toggle.
    sig_rows = list(
        db.execute(
            select(Signal)
            .where(Signal.detected_at >= since)
            .order_by(Signal.score.desc(), Signal.detected_at.desc())
            .limit(_SIGNAL_FETCH)
        ).scalars()
    )
    clusters = _ranked_signal_clusters(db, sig_rows)

    def _sig(cl: dict) -> BriefSignal:
        s = cl["head"]
        return BriefSignal(
            title=s.title, why=s.why, signal_type=s.signal_type, score=s.score,
            url=s.url, industry=cl["industry"], cluster_key=cl["key"],
            cluster_size=cl["size"],
        )

    industry_cl = [c for c in clusters if c["industry"]]
    academic_cl = [c for c in clusters if not c["industry"]]
    new_signals = [_sig(c) for c in industry_cl[:_SIGNAL_LIMIT]]
    academic_items = [_sig(c) for c in academic_cl[:_SIGNAL_LIMIT]]
    sig_total = db.execute(
        select(func.count(Signal.id)).where(Signal.detected_at >= since)
    ).scalar_one()

    # Upcoming catalysts in the next two weeks.
    horizon = now.date() + timedelta(days=_CATALYST_HORIZON_DAYS)
    cat_rows = list(
        db.execute(
            select(Catalyst)
            .where(Catalyst.event_date >= now.date(), Catalyst.event_date <= horizon)
            .order_by(Catalyst.event_date.asc())
            .limit(8)
        ).scalars()
    )
    upcoming = [
        BriefCatalyst(
            event_date=c.event_date.isoformat(),
            title=c.title,
            catalyst_type=c.catalyst_type,
            company=c.company,
            indication=c.indication,
        )
        for c in cat_rows
    ]
    cat_total = db.execute(
        select(func.count(Catalyst.id)).where(
            Catalyst.event_date >= now.date(), Catalyst.event_date <= horizon
        )
    ).scalar_one()

    pending = db.execute(
        select(func.count(Alert.id)).where(Alert.status == AlertStatus.pending_review)
    ).scalar_one()

    return MorningBrief(
        since=since,
        is_first_login=is_first,
        pending_review=int(pending),
        counts={
            "high_articles": int(high_total),
            "signals": int(sig_total),
            "catalysts_14d": int(cat_total),
        },
        new_articles=new_articles,
        new_signals=new_signals,
        upcoming_catalysts=upcoming,
        academic_count=len(academic_cl),
        academic_items=academic_items,
    )


_NARRATIVE_SYSTEM = """You are a senior pharmaceutical competitive-intelligence \
analyst writing the opening narrative of a leadership morning brief.

From the numbered ITEMS (recent change-signals, upcoming catalysts and new \
high-priority coverage), write 1-2 SHORT paragraphs: WHAT CHANGED since the \
reader's last visit and WHY IT MATTERS, then a final one-line "Watch next:".

Use ONLY the items provided — never invent companies, assets or dates. Be \
specific and concise. If the items are thin, keep it to a sentence. No headings, \
no preamble, no sign-off."""


class BriefNarrative(BaseModel):
    narrative: str
    model: str | None
    item_count: int


@router.get("/brief/narrative", response_model=BriefNarrative)
def brief_narrative(
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
    visible=Depends(get_visible_indications),
) -> BriefNarrative:
    """Autonomous "what changed & why" narrative for the morning brief (F82).

    The article items feeding the narrative are tenant-scoped (mechanism #1). P4-C4: signals +
    catalysts are now ALSO scoped to the reader's visible indications (by their ``indication`` column)
    so a bounded user's brief is about THEIR indications, not the whole 3,000-indication corpus — a
    no-op for ALL / platform-internal readers (today's single-team behavior). The .limit() caps keep
    the LLM prompt the same size whether the reader owns 3 or 300 indications (cost flat, group D)."""
    from app.llm import run_template

    now = datetime.now(timezone.utc)
    since = _brief_since(user, now)
    horizon = now.date() + timedelta(days=_CATALYST_HORIZON_DAYS)

    sig_stmt = select(Signal).where(Signal.detected_at >= since)
    cat_stmt = select(Catalyst).where(Catalyst.event_date >= now.date(), Catalyst.event_date <= horizon)
    if visible is not ALL:  # P4-C4: bounded reader → only their indications' signals/catalysts
        scoped = list(visible)
        sig_stmt = sig_stmt.where(Signal.indication.in_(scoped))
        cat_stmt = cat_stmt.where(Catalyst.indication.in_(scoped))
    signals = list(db.execute(
        sig_stmt.order_by(Signal.score.desc(), Signal.detected_at.desc()).limit(10)
    ).scalars())
    catalysts = list(db.execute(
        cat_stmt.order_by(Catalyst.event_date.asc()).limit(8)
    ).scalars())
    art_stmt = (
        select(Article, ArticleAIAnalysis)
        .join(ArticleAIAnalysis, ArticleAIAnalysis.article_id == Article.id)
        .where(Article.created_at >= since, ArticleAIAnalysis.priority == Priority.high)
    )
    art_clause = scope_clause("ArticleAIAnalysis", visible)
    if art_clause is not None:
        art_stmt = art_stmt.where(art_clause)
    arts = db.execute(
        art_stmt.order_by(Article.created_at.desc()).limit(8)
    ).all()

    items: list[str] = []
    for s in signals:
        items.append(f"SIGNAL ({s.signal_type}): {s.title}" + (f" — {s.why}" if s.why else ""))
    for c in catalysts:
        items.append(f"UPCOMING {c.event_date.isoformat()} ({c.catalyst_type}): {c.title}")
    for a, an in arts:
        ev = (an.event_type or "") if an else ""
        items.append(f"NEWS ({ev}): {a.title}")

    if not items:
        pending = db.execute(
            select(func.count(Alert.id)).where(Alert.status == AlertStatus.pending_review)
        ).scalar_one()
        if pending:
            msg = (
                f"No new developments since your last visit, but {pending} "
                f"alert{'s' if pending != 1 else ''} await your review."
            )
        else:
            msg = "Nothing material has changed since your last visit — the landscape is quiet."
        return BriefNarrative(narrative=msg, model=None, item_count=0)

    context = "ITEMS:\n" + "\n".join(f"[{i + 1}] {x}" for i, x in enumerate(items))
    result = run_template(_NARRATIVE_SYSTEM, context)
    return BriefNarrative(
        narrative=(result.get("content") or "").strip() or "Brief unavailable.",
        model=result.get("model"),
        item_count=len(items),
    )

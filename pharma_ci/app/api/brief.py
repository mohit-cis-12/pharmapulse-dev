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
from sqlalchemy.orm import Session

from app.database import get_db
from app.dependencies import get_current_user
from app.models.alert import Alert, AlertStatus
from app.models.article import Article
from app.models.enrichment import ArticleAIAnalysis, Priority
from app.models.intelligence import Catalyst, Signal
from app.models.source import Source
from app.models.user import User

router = APIRouter(prefix="/me", tags=["brief"])

_FALLBACK_DAYS = 7
_CATALYST_HORIZON_DAYS = 14
# Minimum window the brief always covers, so logging in twice in a morning
# doesn't shrink "since last login" to nothing and hide a real backlog.
_LOOKBACK_FLOOR_HOURS = 72


def _brief_since(user, now: datetime) -> datetime:
    """Window start: the previous login, but never more recent than the lookback
    floor (first-ever login falls back to the longer default window)."""
    if user.previous_login_at is None:
        return now - timedelta(days=_FALLBACK_DAYS)
    return min(user.previous_login_at, now - timedelta(hours=_LOOKBACK_FLOOR_HOURS))


def _first_indication(an) -> str | None:
    """The article's primary indication — content-derived when classified, else
    the feed-stamped value (NULL → fall back, [] → off-topic → None)."""
    if an is None:
        return None
    eff = an.content_indications if an.content_indications is not None else an.indications
    return eff[0] if eff else None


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


@router.get("/brief", response_model=MorningBrief)
def morning_brief(
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> MorningBrief:
    now = datetime.now(timezone.utc)
    since = _brief_since(user, now)
    is_first = user.previous_login_at is None

    # New high-priority coverage since last login.
    art_rows = db.execute(
        select(Article, ArticleAIAnalysis, Source.name)
        .join(ArticleAIAnalysis, ArticleAIAnalysis.article_id == Article.id)
        .join(Source, Source.id == Article.source_id, isouter=True)
        .where(Article.created_at >= since)
        .where(ArticleAIAnalysis.priority == Priority.high)
        .order_by(Article.created_at.desc())
        .limit(10)
    ).all()
    new_articles = [
        BriefArticle(
            id=str(a.id),
            title=a.title,
            url=a.canonical_url or a.url,
            source_name=src or a.publisher,
            event_type=an.event_type if an else None,
            indication=_first_indication(an),
            created_at=a.created_at,
        )
        for a, an, src in art_rows
    ]
    high_total = db.execute(
        select(func.count(Article.id))
        .join(ArticleAIAnalysis, ArticleAIAnalysis.article_id == Article.id)
        .where(Article.created_at >= since, ArticleAIAnalysis.priority == Priority.high)
    ).scalar_one()

    # Fresh signals since last login.
    sig_rows = list(
        db.execute(
            select(Signal)
            .where(Signal.detected_at >= since)
            .order_by(Signal.score.desc(), Signal.detected_at.desc())
            .limit(8)
        ).scalars()
    )
    new_signals = [
        BriefSignal(
            title=s.title, why=s.why, signal_type=s.signal_type, score=s.score, url=s.url
        )
        for s in sig_rows
    ]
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
) -> BriefNarrative:
    """Autonomous "what changed & why" narrative for the morning brief (F82)."""
    from app.llm import run_template

    now = datetime.now(timezone.utc)
    since = _brief_since(user, now)
    horizon = now.date() + timedelta(days=_CATALYST_HORIZON_DAYS)

    signals = list(db.execute(
        select(Signal).where(Signal.detected_at >= since)
        .order_by(Signal.score.desc(), Signal.detected_at.desc()).limit(10)
    ).scalars())
    catalysts = list(db.execute(
        select(Catalyst).where(Catalyst.event_date >= now.date(), Catalyst.event_date <= horizon)
        .order_by(Catalyst.event_date.asc()).limit(8)
    ).scalars())
    arts = db.execute(
        select(Article, ArticleAIAnalysis)
        .join(ArticleAIAnalysis, ArticleAIAnalysis.article_id == Article.id)
        .where(Article.created_at >= since, ArticleAIAnalysis.priority == Priority.high)
        .order_by(Article.created_at.desc()).limit(8)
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

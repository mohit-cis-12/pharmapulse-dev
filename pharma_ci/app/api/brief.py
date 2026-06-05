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
    since = user.previous_login_at or (now - timedelta(days=_FALLBACK_DAYS))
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
            indication=(an.indications[0] if an and an.indications else None),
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

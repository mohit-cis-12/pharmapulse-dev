"""Deal & licensing tracker (Plan.txt A9).

A structured M&A / partnership / licensing view over the enriched corpus. Catches
deals two ways so it works even when the LLM mis-typed the event: an explicit
``event_type == 'ma_licensing'`` OR a deal keyword in the title/headline/summary
("acquire", "license", "partnership", "merger", "collaboration", "takeover").

  GET /deals  — recent deals (filterable by indication + window).
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.database import get_db
from app.dependencies import get_current_user, require_section
from app.entitlements import ALL, get_visible_indications
from app.models.article import Article, ArticleStatus
from app.models.enrichment import ArticleAIAnalysis, Priority
from app.scope_gateway import scope_clause

router = APIRouter(prefix="/deals", tags=["deals"], dependencies=[Depends(require_section("intelligence"))])

_DEAL_KEYWORDS = [
    "acqui", "licens", "partnership", "merger", "collaborat", "buyout",
    "takeover", "to acquire", "joint venture",
]
_HIDDEN = [ArticleStatus.filtered_out, ArticleStatus.duplicate]

# Deal-kind classification (most → least consequential). A director triages an
# acquisition very differently from a collaboration, so we surface the kind
# explicitly rather than leaning on the generic, unreliable article `priority`
# (which mis-tagged the 89bio→Roche MASH M&A as "ignore").
_KIND_RULES = [
    ("acquisition", ("acqui", "merger", "buyout", "takeover", "to acquire")),
    ("licensing", ("licens",)),
    ("partnership", ("partnership", "collaborat", "joint venture", "alliance")),
]


def _deal_kind(*texts: str | None) -> str:
    blob = " ".join(t.lower() for t in texts if t)
    for kind, kws in _KIND_RULES:
        if any(k in blob for k in kws):
            return kind
    return "deal"


class DealItem(BaseModel):
    id: str
    date: datetime | None
    deal_kind: str
    headline: str | None
    summary: str | None
    companies: list[str]
    products: list[str]
    business_impact: str | None
    competitive_implications: str | None
    geography: list[str]
    indications: list[str]
    priority: str | None
    url: str | None


def _company_names(val) -> list[str]:
    out: list[str] = []
    for c in val or []:
        n = c.get("name") if isinstance(c, dict) else c
        if isinstance(n, str) and n.strip():
            out.append(n.strip())
    return out


@router.get("", response_model=list[DealItem])
def list_deals(
    days: int = Query(default=365, ge=1, le=1095),
    indication: str | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=300),
    db: Session = Depends(get_db),
    _user=Depends(get_current_user),
    visible=Depends(get_visible_indications),
) -> list[DealItem]:
    cutoff = datetime.now(timezone.utc) - timedelta(days=days)
    match = [ArticleAIAnalysis.event_type == "ma_licensing"]
    for k in _DEAL_KEYWORDS:
        like = f"%{k}%"
        match.append(Article.title.ilike(like))
        match.append(ArticleAIAnalysis.headline.ilike(like))
        match.append(ArticleAIAnalysis.summary.ilike(like))

    filters = [Article.status.notin_(_HIDDEN), or_(*match), Article.scraped_at >= cutoff]
    if indication and indication.upper() != "ALL":
        filters.append(ArticleAIAnalysis.indications.any(indication.upper()))
    # Tenant scope (mechanism #1): only deals whose analysis content_indications
    # overlaps the caller's entitlement (no-op for ALL).
    art_clause = scope_clause("ArticleAIAnalysis", visible)
    if art_clause is not None:
        filters.append(art_clause)

    rows = db.execute(
        select(Article, ArticleAIAnalysis)
        .join(ArticleAIAnalysis, ArticleAIAnalysis.article_id == Article.id)
        .where(*filters)
        .order_by(Article.published_at.desc().nullslast(), Article.scraped_at.desc())
        .limit(limit)
    ).all()

    return [
        DealItem(
            id=str(art.id),
            date=art.published_at or art.scraped_at,
            deal_kind=_deal_kind(art.title, an.headline, an.summary),
            headline=(an.headline or art.title),
            summary=an.summary,
            companies=_company_names(an.companies),
            products=list(an.products or []),
            business_impact=an.business_impact,
            competitive_implications=an.competitive_implications,
            geography=list(an.geography or []),
            indications=[
                i for i in (an.indications or [])
                if visible is ALL or i in visible
            ],
            priority=(an.priority.value if isinstance(an.priority, Priority) else None),
            url=art.canonical_url or art.url,
        )
        for art, an in rows
    ]

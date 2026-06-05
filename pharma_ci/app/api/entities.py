"""Entities API — competitor / asset intelligence pages.

Aggregates the normalized entities written by ``app.entities`` (companies,
products, molecules, regulators on ``article_entities.normalized_value``) into:

* ``GET /entities``                       — ranked list of entities of a type.
* ``GET /entities/{type}/{name}``         — one entity: recent news, the
  event-type / indication breakdown, known aliases.

Read-only; any signed-in user. This is the "all news on Madrigal / resmetirom"
view the architecture spec calls an Entity page.
"""
from __future__ import annotations

from collections import Counter

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.background_intel import find_matching_company
from app.database import get_db
from app.dependencies import get_current_user
from app.entity_intel import intel_context, intel_for_entity
from app.llm import run_template
from app.models.article import Article, ArticleEntity, EntityType
from app.models.enrichment import ArticleAIAnalysis, Priority
from app.models.source import Source
from app.models.user import EntityAlias
from app.schemas.entity import (
    EntityArticleItem,
    EntityDetail,
    EntityIntelItem,
    EntityListItem,
    EntityStat,
)

router = APIRouter(
    prefix="/entities", tags=["entities"], dependencies=[Depends(get_current_user)]
)

_STATS_SAMPLE = 500  # cap rows pulled for the breakdown/recent list


def _parse_type(value: str) -> EntityType:
    try:
        return EntityType(value)
    except ValueError:
        raise HTTPException(
            status_code=422,
            detail=f"Unknown entity type: {value!r} (use company/product/molecule/regulator).",
        )


def _to_item(art: Article, an: ArticleAIAnalysis | None, source_name: str | None) -> EntityArticleItem:
    return EntityArticleItem(
        id=str(art.id),
        title=art.title,
        url=art.url,
        source_name=source_name or art.publisher,
        published_at=art.published_at,
        created_at=art.created_at,
        priority=(an.priority.value if (an and isinstance(an.priority, Priority)) else None),
        event_type=(an.event_type if an else None),
        indications=list(an.indications) if (an and an.indications) else [],
        summary=(an.summary if an else None),
    )


@router.get("", response_model=list[EntityListItem])
def list_entities(
    type: str = Query(default="company"),
    q: str | None = Query(default=None, description="Case-insensitive name filter"),
    limit: int = Query(default=60, ge=1, le=200),
    db: Session = Depends(get_db),
) -> list[EntityListItem]:
    """Entities of a type, ranked by how many articles mention them."""
    et = _parse_type(type)
    conds = [ArticleEntity.entity_type == et, ArticleEntity.normalized_value.isnot(None)]
    if q:
        conds.append(ArticleEntity.normalized_value.ilike(f"%{q}%"))

    cnt = func.count(func.distinct(ArticleEntity.article_id))
    stmt = (
        select(ArticleEntity.normalized_value, cnt, func.max(Article.created_at))
        .join(Article, Article.id == ArticleEntity.article_id)
        .where(*conds)
        .group_by(ArticleEntity.normalized_value)
        .order_by(cnt.desc())
        .limit(limit)
    )
    rows = db.execute(stmt).all()
    return [
        EntityListItem(entity_type=et.value, name=r[0], article_count=r[1], last_seen=r[2])
        for r in rows
    ]


@router.get("/{entity_type}/{entity_value:path}", response_model=EntityDetail)
def entity_detail(
    entity_type: str, entity_value: str, db: Session = Depends(get_db)
) -> EntityDetail:
    """One entity: recent news + event-type/indication breakdown + aliases."""
    et = _parse_type(entity_type)
    name = entity_value.strip()
    base = [ArticleEntity.entity_type == et, ArticleEntity.normalized_value == name]

    total = db.execute(
        select(func.count(func.distinct(ArticleEntity.article_id))).where(*base)
    ).scalar_one()

    aliases = sorted(
        {
            a
            for a in db.execute(
                select(EntityAlias.alias).where(EntityAlias.canonical_name == name)
            ).scalars().all()
            if a
        }
    )

    rows: list = []
    if total:
        art_ids = select(ArticleEntity.article_id).where(*base).distinct().subquery()
        rows = db.execute(
            select(Article, ArticleAIAnalysis, Source.name)
            .join(ArticleAIAnalysis, ArticleAIAnalysis.article_id == Article.id, isouter=True)
            .join(Source, Source.id == Article.source_id, isouter=True)
            .where(Article.id.in_(select(art_ids.c.article_id)))
            .order_by(Article.created_at.desc())
            .limit(_STATS_SAMPLE)
        ).all()

    ev: Counter = Counter()
    ind: Counter = Counter()
    for _art, an, _src in rows:
        if an and an.event_type:
            ev[an.event_type] += 1
        if an and an.indications:
            for i in an.indications:
                ind[i] += 1

    intel_rows = intel_for_entity(db, et.value, name)

    return EntityDetail(
        entity_type=et.value,
        name=name,
        article_count=total,
        last_seen=(rows[0][0].created_at if rows else None),
        aliases=aliases,
        by_event_type=[EntityStat(label=k, count=v) for k, v in ev.most_common()],
        by_indication=[EntityStat(label=k, count=v) for k, v in ind.most_common()],
        recent_articles=[_to_item(a, an, src) for (a, an, src) in rows[:25]],
        intel=[
            EntityIntelItem(
                id=str(r.id),
                fact=r.fact,
                category=r.category,
                source_label=r.source_label,
                created_at=r.created_at,
            )
            for r in intel_rows
        ],
    )


_BATTLECARD_SYSTEM = """You are a pharmaceutical competitive-intelligence analyst writing a \
concise COMPETITOR BATTLECARD for internal use.

Use ONLY the provided context (recent coverage + any company background). Never \
invent facts. If the context lacks something, omit that section.

Output scannable Markdown with these sections (drop any with no content):
## Snapshot
## Pipeline & Key Assets
## Recent Developments
## Strengths
## Watch-outs & Risks
## Competitive Positioning

Be specific and data-dense: drug/molecule names, mechanisms, trial names and \
phases, dates, endpoints, deal terms. Use bullet points. No preamble or sign-off."""


@router.post("/{entity_type}/{entity_value:path}/battlecard")
def battlecard(
    entity_type: str, entity_value: str, db: Session = Depends(get_db)
) -> dict:
    """Generate a competitor battlecard (Markdown) from this entity's coverage."""
    et = _parse_type(entity_type)
    name = entity_value.strip()
    base = [ArticleEntity.entity_type == et, ArticleEntity.normalized_value == name]
    art_ids = select(ArticleEntity.article_id).where(*base).distinct().subquery()
    rows = db.execute(
        select(Article, ArticleAIAnalysis)
        .join(ArticleAIAnalysis, ArticleAIAnalysis.article_id == Article.id, isouter=True)
        .where(Article.id.in_(select(art_ids.c.article_id)))
        .order_by(Article.created_at.desc())
        .limit(25)
    ).all()

    lines = [f"ENTITY: {name} ({et.value})", ""]
    if et == EntityType.company:
        match = find_matching_company(name)
        if match:
            lines += ["COMPANY BACKGROUND (closed corpus):", match[1][:4000], ""]
    # Feed accumulated intel from past client alerts back into generation.
    intel = intel_context(db, [name])
    if intel:
        lines += [intel, ""]
    lines.append("RECENT COVERAGE:")
    for art, an in rows:
        when = art.created_at.date().isoformat() if art.created_at else ""
        ev = (an.event_type if an else "") or ""
        summ = ((an.summary if an else "") or "")[:300]
        lines.append(f"- [{when}] ({ev}) {art.title}\n  {summ}")
    context = "\n".join(lines)[:16000]

    result = run_template(_BATTLECARD_SYSTEM, context)
    return {
        "name": name,
        "entity_type": et.value,
        "markdown": result["content"],
        "model": result["model"],
        "article_count": len(rows),
    }

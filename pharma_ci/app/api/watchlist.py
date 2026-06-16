"""Watchlist API — per-user 'follows' and a personalized feed.

A user follows canonical entities (companies / products / molecules); the feed
returns recent coverage across everything they follow. Reuses the normalized
``article_entities`` index and the entity article shape.
"""
from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Session

from app.database import get_db
from app.dependencies import get_current_user
from app.entitlements import ALL, get_visible_indications
from app.models.article import Article, ArticleEntity, EntityType
from app.models.enrichment import ArticleAIAnalysis, Priority
from app.models.source import Source
from app.models.user import EntityFollow, SavedSearch, User, Watchlist
from app.schemas.entity import EntityArticleItem
from app.scope_gateway import scope_clause

router = APIRouter(tags=["watchlist"], dependencies=[Depends(get_current_user)])

_VALID_TYPES = {e.value for e in EntityType}

# "My Assets" — the user's OWN programs, stored as a single reserved Watchlist
# row (products = the asset names). Grounded "So What?" synthesis frames its
# IMPLICATIONS FOR US relative to this list (Plan.txt A5). Reuses the existing
# watchlists table, so no new migration.
_MY_ASSETS_NAME = "My Assets"
_MAX_ASSETS = 50


def _my_assets_row(db: Session, user_id) -> Watchlist | None:
    return (
        db.query(Watchlist)
        .filter(Watchlist.user_id == user_id, Watchlist.name == _MY_ASSETS_NAME)
        .first()
    )


def get_user_assets(db: Session, user_id) -> list[str]:
    """The user's saved 'My Assets' list (empty when unset). Reused by synthesis."""
    row = _my_assets_row(db, user_id)
    return [a for a in (row.products or []) if a] if row else []


class FollowItem(BaseModel):
    entity_type: str
    entity_value: str


@router.get("/me/follows", response_model=list[FollowItem])
def list_follows(
    db: Session = Depends(get_db), user: User = Depends(get_current_user)
) -> list[FollowItem]:
    rows = (
        db.query(EntityFollow)
        .filter(EntityFollow.user_id == user.id)
        .order_by(EntityFollow.created_at.desc())
        .all()
    )
    return [FollowItem(entity_type=r.entity_type, entity_value=r.entity_value) for r in rows]


@router.post("/me/follows", response_model=FollowItem, status_code=201)
def add_follow(
    payload: FollowItem,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> FollowItem:
    et = payload.entity_type.strip().lower()
    val = payload.entity_value.strip()
    if et not in _VALID_TYPES:
        raise HTTPException(status_code=422, detail=f"Unknown entity type: {et}")
    if not val:
        raise HTTPException(status_code=422, detail="entity_value is required.")
    exists = (
        db.query(EntityFollow)
        .filter(
            EntityFollow.user_id == user.id,
            EntityFollow.entity_type == et,
            EntityFollow.entity_value == val,
        )
        .first()
    )
    if exists is None:
        db.add(EntityFollow(user_id=user.id, entity_type=et, entity_value=val))
        db.commit()
    return FollowItem(entity_type=et, entity_value=val)


@router.delete("/me/follows")
def remove_follow(
    entity_type: str = Query(...),
    entity_value: str = Query(...),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> dict:
    db.query(EntityFollow).filter(
        EntityFollow.user_id == user.id,
        EntityFollow.entity_type == entity_type.strip().lower(),
        EntityFollow.entity_value == entity_value.strip(),
    ).delete()
    db.commit()
    return {"ok": True}


class MyAssets(BaseModel):
    assets: list[str]


@router.get("/me/assets", response_model=MyAssets)
def list_my_assets(
    db: Session = Depends(get_db), user: User = Depends(get_current_user)
) -> MyAssets:
    """The signed-in user's 'My Assets' list (the programs synthesis writes for)."""
    return MyAssets(assets=get_user_assets(db, user.id))


@router.put("/me/assets", response_model=MyAssets)
def set_my_assets(
    payload: MyAssets,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> MyAssets:
    """Replace the user's 'My Assets' list."""
    clean: list[str] = []
    seen: set[str] = set()
    for a in payload.assets or []:
        v = (a or "").strip()
        key = v.lower()
        if v and key not in seen:
            seen.add(key)
            clean.append(v[:200])
        if len(clean) >= _MAX_ASSETS:
            break
    row = _my_assets_row(db, user.id)
    if row is None:
        db.add(Watchlist(user_id=user.id, name=_MY_ASSETS_NAME, products=clean))
    else:
        row.products = clean
    db.commit()
    return MyAssets(assets=clean)


class SavedSearchItem(BaseModel):
    id: str
    name: str
    kind: str
    query: str | None


class SavedSearchCreate(BaseModel):
    name: str
    kind: str = "entity"
    query: str | None = None


@router.get("/me/searches", response_model=list[SavedSearchItem])
def list_searches(
    db: Session = Depends(get_db), user: User = Depends(get_current_user)
) -> list[SavedSearchItem]:
    rows = (
        db.query(SavedSearch)
        .filter(SavedSearch.user_id == user.id)
        .order_by(SavedSearch.created_at.desc())
        .all()
    )
    return [SavedSearchItem(id=str(r.id), name=r.name, kind=r.kind, query=r.query) for r in rows]


@router.post("/me/searches", response_model=SavedSearchItem, status_code=201)
def add_search(
    payload: SavedSearchCreate,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> SavedSearchItem:
    name = payload.name.strip()
    if not name:
        raise HTTPException(status_code=422, detail="name is required.")
    s = SavedSearch(
        user_id=user.id, name=name, kind=(payload.kind or "entity"), query=payload.query,
    )
    db.add(s)
    db.commit()
    db.refresh(s)
    return SavedSearchItem(id=str(s.id), name=s.name, kind=s.kind, query=s.query)


@router.delete("/me/searches/{search_id}")
def delete_search(
    search_id: str,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> dict:
    try:
        sid = uuid.UUID(search_id)
    except ValueError:
        raise HTTPException(status_code=404, detail="Not found.")
    db.query(SavedSearch).filter(
        SavedSearch.id == sid, SavedSearch.user_id == user.id
    ).delete()
    db.commit()
    return {"ok": True}


class AssignmentItem(BaseModel):
    id: str
    article_id: str
    body: str
    author_name: str | None
    created_at: str | None


@router.get("/me/assignments", response_model=list[AssignmentItem])
def my_assignments(
    db: Session = Depends(get_db), user: User = Depends(get_current_user)
) -> list[AssignmentItem]:
    """Comments assigned to me via @mention or explicit assignment (D58b)."""
    from app.models.collab import ArticleComment

    email = (user.email or "").lower()
    rows = list(
        db.execute(
            select(ArticleComment)
            .where(ArticleComment.assignee == email)
            .order_by(ArticleComment.created_at.desc())
            .limit(100)
        ).scalars()
    )
    return [
        AssignmentItem(
            id=str(c.id),
            article_id=str(c.article_id),
            body=c.body,
            author_name=c.author_name,
            created_at=c.created_at.isoformat() if c.created_at else None,
        )
        for c in rows
    ]


@router.get("/me/watchlist/feed", response_model=list[EntityArticleItem])
def watchlist_feed(
    limit: int = Query(default=40, ge=1, le=200),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
    visible=Depends(get_visible_indications),
) -> list[EntityArticleItem]:
    """Recent coverage across the user's followed entities. Tenant-scoped
    (mechanism #1): only articles whose analysis content_indications overlaps the
    caller's entitlement; the per-item indications field is value-scoped. No-op for ALL."""
    follows = db.query(EntityFollow).filter(EntityFollow.user_id == user.id).all()
    conds = []
    for f in follows:
        try:
            conds.append(
                and_(
                    ArticleEntity.entity_type == EntityType(f.entity_type),
                    ArticleEntity.normalized_value == f.entity_value,
                )
            )
        except ValueError:
            continue
    if not conds:
        return []

    art_ids = select(ArticleEntity.article_id).where(or_(*conds)).distinct().subquery()
    feed_where = [Article.id.in_(select(art_ids.c.article_id))]
    art_clause = scope_clause("ArticleAIAnalysis", visible)
    if art_clause is not None:
        # Under scope the analysis-overlap predicate makes the outer-join effectively
        # inner (un-enriched/unentitled articles drop) — intended fail-closed behavior.
        feed_where.append(art_clause)
    rows = db.execute(
        select(Article, ArticleAIAnalysis, Source.name)
        .join(ArticleAIAnalysis, ArticleAIAnalysis.article_id == Article.id, isouter=True)
        .join(Source, Source.id == Article.source_id, isouter=True)
        .where(*feed_where)
        .order_by(Article.created_at.desc())
        .limit(limit)
    ).all()

    return [
        EntityArticleItem(
            id=str(art.id),
            title=art.title,
            url=art.url,
            source_name=src or art.publisher,
            published_at=art.published_at,
            created_at=art.created_at,
            priority=(an.priority.value if (an and isinstance(an.priority, Priority)) else None),
            event_type=(an.event_type if an else None),
            indications=(
                [i for i in (an.indications or []) if visible is ALL or i in visible]
                if (an and an.indications) else []
            ),
            summary=(an.summary if an else None),
        )
        for (art, an, src) in rows
    ]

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
from app.models.article import Article, ArticleEntity, EntityType
from app.models.enrichment import ArticleAIAnalysis, Priority
from app.models.source import Source
from app.models.user import EntityFollow, SavedSearch, User
from app.schemas.entity import EntityArticleItem

router = APIRouter(tags=["watchlist"], dependencies=[Depends(get_current_user)])

_VALID_TYPES = {e.value for e in EntityType}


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


@router.get("/me/watchlist/feed", response_model=list[EntityArticleItem])
def watchlist_feed(
    limit: int = Query(default=40, ge=1, le=200),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> list[EntityArticleItem]:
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
    rows = db.execute(
        select(Article, ArticleAIAnalysis, Source.name)
        .join(ArticleAIAnalysis, ArticleAIAnalysis.article_id == Article.id, isouter=True)
        .join(Source, Source.id == Article.source_id, isouter=True)
        .where(Article.id.in_(select(art_ids.c.article_id)))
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
            indications=list(an.indications) if (an and an.indications) else [],
            summary=(an.summary if an else None),
        )
        for (art, an, src) in rows
    ]

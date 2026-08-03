"""Collections / decks API (Plan.txt D59).

Saved decks of articles with a public read-only share link.

  GET    /collections                 — my decks (with item counts)
  POST   /collections                 — create a deck
  GET    /collections/{id}            — one deck + its items (owner)
  DELETE /collections/{id}            — delete a deck
  POST   /collections/{id}/items      — add an article {article_id, title?, url?}
  DELETE /collections/{id}/items/{article_id} — remove an article
  GET    /collections/shared/{token}  — public read-only view (no auth)
"""
from __future__ import annotations

import uuid
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.database import get_db
from app.dependencies import get_current_user, require_section
from app.models.collab import Collection, CollectionItem
from app.models.user import User

router = APIRouter(
    prefix="/collections",
    tags=["collections"],
    dependencies=[Depends(require_section("competitors"))],
)

# Deliberately UNGATED, and deliberately a separate router — see catalysts.py for the full
# rationale. `/shared/{token}` is the public share-link feature: the opaque share_token IS
# the access control, and recipients open it with no session at all. A router-level
# dependency would 401 every shared deck before the token was ever looked up.
public_router = APIRouter(prefix="/collections", tags=["collections"])


class CollectionItemOut(BaseModel):
    article_id: str
    title: str | None
    url: str | None
    added_at: datetime | None


class CollectionOut(BaseModel):
    id: str
    name: str
    share_token: str
    item_count: int
    created_at: datetime | None


class CollectionDetail(CollectionOut):
    items: list[CollectionItemOut]


class CollectionCreate(BaseModel):
    name: str


class ItemCreate(BaseModel):
    article_id: str
    title: str | None = None
    url: str | None = None


def _cid(s: str) -> uuid.UUID:
    try:
        return uuid.UUID(s)
    except ValueError:
        raise HTTPException(status_code=404, detail="Collection not found.")


def _count(db: Session, cid) -> int:
    return int(db.execute(
        select(func.count()).select_from(CollectionItem).where(CollectionItem.collection_id == cid)
    ).scalar_one())


def _owned(db: Session, cid: str, user: User) -> Collection:
    c = db.get(Collection, _cid(cid))
    if c is None or c.user_id != user.id:
        raise HTTPException(status_code=404, detail="Collection not found.")
    return c


@router.get("", response_model=list[CollectionOut])
def list_collections(db: Session = Depends(get_db), user: User = Depends(get_current_user)) -> list[CollectionOut]:
    cols = list(db.execute(
        select(Collection).where(Collection.user_id == user.id).order_by(Collection.created_at.desc())
    ).scalars())
    return [CollectionOut(id=str(c.id), name=c.name, share_token=c.share_token,
                          item_count=_count(db, c.id), created_at=c.created_at) for c in cols]


@router.post("", response_model=CollectionOut, status_code=201)
def create_collection(payload: CollectionCreate, db: Session = Depends(get_db), user: User = Depends(get_current_user)) -> CollectionOut:
    name = (payload.name or "").strip()
    if not name:
        raise HTTPException(status_code=422, detail="name is required.")
    c = Collection(user_id=user.id, name=name[:255], share_token=uuid.uuid4().hex)
    db.add(c)
    db.commit()
    db.refresh(c)
    return CollectionOut(id=str(c.id), name=c.name, share_token=c.share_token, item_count=0, created_at=c.created_at)


@public_router.get("/shared/{token}", response_model=CollectionDetail)
def shared_collection(token: str, db: Session = Depends(get_db)) -> CollectionDetail:
    """Public read-only view of a shared deck (no auth)."""
    c = db.execute(select(Collection).where(Collection.share_token == token)).scalar_one_or_none()
    if c is None:
        raise HTTPException(status_code=404, detail="Shared collection not found.")
    items = list(db.execute(
        select(CollectionItem).where(CollectionItem.collection_id == c.id).order_by(CollectionItem.added_at.desc())
    ).scalars())
    return CollectionDetail(
        id=str(c.id), name=c.name, share_token=c.share_token, item_count=len(items), created_at=c.created_at,
        items=[CollectionItemOut(article_id=str(i.article_id), title=i.title, url=i.url, added_at=i.added_at) for i in items],
    )


@router.get("/{collection_id}", response_model=CollectionDetail)
def get_collection(collection_id: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)) -> CollectionDetail:
    c = _owned(db, collection_id, user)
    items = list(db.execute(
        select(CollectionItem).where(CollectionItem.collection_id == c.id).order_by(CollectionItem.added_at.desc())
    ).scalars())
    return CollectionDetail(
        id=str(c.id), name=c.name, share_token=c.share_token, item_count=len(items), created_at=c.created_at,
        items=[CollectionItemOut(article_id=str(i.article_id), title=i.title, url=i.url, added_at=i.added_at) for i in items],
    )


@router.delete("/{collection_id}")
def delete_collection(collection_id: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)) -> dict:
    c = _owned(db, collection_id, user)
    db.delete(c)
    db.commit()
    return {"ok": True}


@router.post("/{collection_id}/items", response_model=CollectionItemOut, status_code=201)
def add_item(collection_id: str, payload: ItemCreate, db: Session = Depends(get_db), user: User = Depends(get_current_user)) -> CollectionItemOut:
    c = _owned(db, collection_id, user)
    aid = _cid(payload.article_id)
    exists = db.execute(
        select(CollectionItem).where(CollectionItem.collection_id == c.id, CollectionItem.article_id == aid)
    ).scalar_one_or_none()
    if exists is None:
        exists = CollectionItem(collection_id=c.id, article_id=aid, title=payload.title, url=payload.url)
        db.add(exists)
        db.commit()
        db.refresh(exists)
    return CollectionItemOut(article_id=str(exists.article_id), title=exists.title, url=exists.url, added_at=exists.added_at)


@router.delete("/{collection_id}/items/{article_id}")
def remove_item(collection_id: str, article_id: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)) -> dict:
    c = _owned(db, collection_id, user)
    db.execute(
        CollectionItem.__table__.delete().where(
            CollectionItem.collection_id == c.id, CollectionItem.article_id == _cid(article_id)
        )
    )
    db.commit()
    return {"ok": True}

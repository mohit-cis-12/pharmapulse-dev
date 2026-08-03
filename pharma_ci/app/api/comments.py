"""Article comments API (Plan.txt D58) — collaborate on the corpus.

  GET  /articles/{id}/comments  — thread for an article (oldest first).
  POST /articles/{id}/comments  — add a comment as the signed-in user.
"""
from __future__ import annotations

import re
import uuid
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

# @mention of an email address inside a comment body.
_MENTION_RE = re.compile(r"@([\w.+-]+@[\w.-]+\.\w+)")

from app.database import get_db
from app.dependencies import get_current_user, require_section
from app.models.collab import ArticleComment
from app.models.user import User

router = APIRouter(prefix="/articles", tags=["comments"], dependencies=[Depends(require_section("news")), Depends(get_current_user)])


class CommentItem(BaseModel):
    id: str
    article_id: str
    author_name: str | None
    body: str
    assignee: str | None
    created_at: datetime | None
    is_mine: bool


class CommentCreate(BaseModel):
    body: str
    assignee: str | None = None


def _aid(article_id: str) -> uuid.UUID:
    try:
        return uuid.UUID(article_id)
    except ValueError:
        raise HTTPException(status_code=404, detail="Article not found.")


@router.get("/{article_id}/comments", response_model=list[CommentItem])
def list_comments(
    article_id: str,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> list[CommentItem]:
    aid = _aid(article_id)
    rows = list(
        db.execute(
            select(ArticleComment)
            .where(ArticleComment.article_id == aid)
            .order_by(ArticleComment.created_at.asc())
        ).scalars()
    )
    return [
        CommentItem(
            id=str(c.id),
            article_id=str(c.article_id),
            author_name=c.author_name,
            body=c.body,
            assignee=c.assignee,
            created_at=c.created_at,
            is_mine=(c.user_id == user.id),
        )
        for c in rows
    ]


@router.post("/{article_id}/comments", response_model=CommentItem, status_code=201)
def add_comment(
    article_id: str,
    payload: CommentCreate,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> CommentItem:
    aid = _aid(article_id)
    body = (payload.body or "").strip()
    if not body:
        raise HTTPException(status_code=422, detail="Comment body is required.")
    # Assignee: explicit, else the first @email mention in the body.
    assignee = (payload.assignee or "").strip().lower() or None
    if assignee is None:
        m = _MENTION_RE.search(body)
        if m:
            assignee = m.group(1).lower()
    c = ArticleComment(
        article_id=aid,
        user_id=user.id,
        author_name=(user.name or user.email),
        body=body[:5000],
        assignee=assignee,
    )
    db.add(c)
    db.commit()
    db.refresh(c)
    return CommentItem(
        id=str(c.id),
        article_id=str(c.article_id),
        author_name=c.author_name,
        body=c.body,
        assignee=c.assignee,
        created_at=c.created_at,
        is_mine=True,
    )

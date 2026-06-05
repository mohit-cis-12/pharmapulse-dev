"""Schemas for the RAG Search Assistant."""
from __future__ import annotations

import uuid

from pydantic import BaseModel, Field


class ChatSource(BaseModel):
    """One retrieved article that informed an answer."""

    n: int
    title: str
    url: str
    article_id: str
    feed_key: str | None = None
    similarity: float | None = None


class ChatRequest(BaseModel):
    """A question for the Search Assistant."""

    question: str = Field(..., min_length=1, max_length=1000)


class ChatResponse(BaseModel):
    """The RAG answer plus the sources it cited."""

    conversation_id: uuid.UUID
    question: str
    answer: str
    sources: list[ChatSource]
    model: str | None = None

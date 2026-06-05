"""Chatbot model — a log of RAG question/answer exchanges.

One row per question asked of the Search Assistant. Stores the answer and
the sources the retrieval surfaced, so every AI answer is auditable (which
articles informed it) — the same audit discipline the rest of the system
applies to alerts.
"""
from __future__ import annotations

import uuid

from sqlalchemy import Column, DateTime, String, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.sql import func

from app.database import Base


class ChatbotConversation(Base):
    """One RAG question/answer exchange."""

    __tablename__ = "chatbot_conversations"

    id = Column(PGUUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    question = Column(Text, nullable=False)
    answer = Column(Text, nullable=True)
    # The retrieved sources that informed the answer: a list of
    # {n, title, url, article_id, similarity}.
    sources_cited = Column(JSONB, nullable=True)
    model = Column(String(100), nullable=True)
    created_at = Column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    def __repr__(self) -> str:
        return f"<ChatbotConversation id={self.id} q={self.question!r:.50}>"

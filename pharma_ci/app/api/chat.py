"""Search Assistant API — RAG question answering over the article archive.

``POST /chat`` runs the retrieval-augmented pipeline (``app.rag``) and logs
every exchange to ``chatbot_conversations`` for auditability.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.database import get_db
from app.dependencies import require_section
from app.entitlements import get_visible_indications
from app.models.chatbot import ChatbotConversation
from app.rag import answer_question
from app.schemas.chat import ChatRequest, ChatResponse, ChatSource

router = APIRouter(prefix="/chat", tags=["chat"], dependencies=[Depends(require_section("agent"))])


@router.post("", response_model=ChatResponse)
def chat(
    payload: ChatRequest,
    db: Session = Depends(get_db),
    visible=Depends(get_visible_indications),
) -> ChatResponse:
    """Answer a question from the archive, with cited sources (tenant-scoped: the RAG
    assistant retrieves + cites only the caller's entitled corpus). No-op for ALL."""
    question = payload.question.strip()
    result = answer_question(db, question, visible)

    convo = ChatbotConversation(
        question=question,
        answer=result["answer"],
        sources_cited=result["sources"],
        model=result.get("model"),
    )
    db.add(convo)
    db.commit()
    db.refresh(convo)

    return ChatResponse(
        conversation_id=convo.id,
        question=question,
        answer=result["answer"],
        sources=[ChatSource(**s) for s in result["sources"]],
        model=result.get("model"),
    )

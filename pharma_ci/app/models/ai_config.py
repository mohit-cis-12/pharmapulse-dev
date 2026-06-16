"""AI model configuration — per-process provider/model selection.

Two independent processes consume an LLM and are configured separately so
they can run on different providers (e.g. high-volume news collation on a
free local model, low-volume alert generation on a cloud model):

* ``collation`` — relevance gate + article enrichment (the summary).
* ``alert``     — the Trigger-Alert template generation.

One row per profile. When no row exists, ``app.llm`` falls back to the
environment defaults so the system still runs unconfigured.
"""
from __future__ import annotations

from sqlalchemy import Column, DateTime, String, Text
from sqlalchemy.sql import func

from app.database import Base


class AIModelConfig(Base):
    """One configured AI profile (``collation`` or ``alert``)."""

    __tablename__ = "ai_model_configs"

    # 'collation' | 'alert'
    profile = Column(String(32), primary_key=True)
    # 'openai' | 'ollama' | 'anthropic' | 'gemini' | 'deepseek'
    provider = Column(String(32), nullable=False)
    model = Column(String(128), nullable=False)
    # Optional — blank means "use the key from the environment". Ollama
    # (local) needs no key at all.
    api_key = Column(Text, nullable=True)
    # Optional custom endpoint — used by the local (Ollama) provider.
    endpoint = Column(String(512), nullable=True)
    updated_at = Column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=True,
    )

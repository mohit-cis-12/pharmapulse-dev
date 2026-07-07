"""CI Scientists Live — AUDIO transcription-engine config (DOCS 17 §4.1).

A tiny per-role registry row (``primary`` | ``live``) selecting which speech
engine transcribes captured audio. This is the AUDIO modality — a different SDK
shape than the chat LLMs — so it lives in its OWN table, NOT in ``ai_model_configs``
and NEVER routed through ``app/llm.py`` (18 §8). Secret/key semantics mirror
``ai_model_configs`` 1:1 (blank/NULL ⇒ env fallback; ``"__CLEAR__"`` wipes).

``params`` (JSONB) is ADDITIVE — ``ai_model_configs`` has no such column, so this
is not a "mirror" of it (17 §12.5).
"""
from __future__ import annotations

from sqlalchemy import Column, DateTime, String, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.sql import func, text

from app.database import Base


class TranscriptionConfig(Base):
    """One transcription role's active engine/model (per-call resolved)."""

    __tablename__ = "transcription_configs"

    # 'primary' | 'live'  (app-validated, matching ai_config's Python style)
    role = Column(String(32), primary_key=True)
    # 'gemini' | 'openai' | 'groq' | 'faster_whisper'
    engine = Column(String(32), nullable=False)
    # 'gemini-2.5-flash' | 'whisper-1' | 'whisper-large-v3-turbo' | 'distil-large-v3' | 'small.en'
    model = Column(String(128), nullable=False)
    api_key = Column(Text, nullable=True)                       # blank/NULL ⇒ env fallback
    endpoint = Column(String(512), nullable=True)               # groq/openai-compatible base_url
    fallback_engine = Column(String(32), nullable=True)         # terminal faster_whisper always applies
    # {beam_size, compute_type, device, language, max_output_tokens} — additive
    params = Column(JSONB, nullable=False, default=dict, server_default=text("'{}'"))
    updated_at = Column(DateTime(timezone=True), server_default=func.now(),
                        onupdate=func.now(), nullable=True)

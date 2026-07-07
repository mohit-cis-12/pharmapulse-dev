"""Schemas for the AI model configuration API."""
from __future__ import annotations

from pydantic import BaseModel, Field

# Native providers. Any OpenAI-compatible model (Kimi/Moonshot, Groq,
# OpenRouter, Together, a local vLLM, …) is reached by picking ``openai`` and
# setting a custom ``endpoint`` (base URL) + that provider's API key.
VALID_PROVIDERS = {"openai", "ollama", "anthropic", "gemini", "deepseek"}
# Embeddings are a separate concern from chat LLMs — Voyage is embeddings-only
# (it can't do chat) and DeepSeek/Anthropic have NO embeddings API at all, so the
# embeddings profile uses its own catalog. "ollama" = local, keyless, offline
# (bge-m3, 1024-dim). DeepSeek is intentionally absent: it has no /embeddings.
EMBEDDING_PROVIDERS = {"openai", "voyage", "ollama"}
# CI Scientists Live adds two switchable TEXT roles (DOCS 17 §3.1). The
# conditional `live_structuring` profile is added here ONLY if the live pane is
# built to call it (guardrail 18 §8 — no dead profiles).
VALID_PROFILES = {
    "collation", "alert", "scrape", "embeddings",
    "event_structuring", "event_exec_summary",
}


class AIProfileRead(BaseModel):
    """One resolved AI profile as returned to the UI.

    ``api_key`` is never returned in full — only whether one is set — so the
    settings page can show a "key configured" state without leaking secrets.
    """

    profile: str
    provider: str
    model: str
    endpoint: str = ""
    has_api_key: bool = False


class AIProfileUpdate(BaseModel):
    """Payload to update one profile from the settings page."""

    provider: str = Field(
        ..., description="openai | ollama | anthropic | gemini | deepseek"
    )
    model: str = Field(..., min_length=1, max_length=128)
    endpoint: str = Field("", max_length=512)
    # Optional. Empty string = leave the existing key untouched; the sentinel
    # "__CLEAR__" wipes it (fall back to the environment key).
    api_key: str = Field("", max_length=512)


class AISettingsRead(BaseModel):
    """The full AI settings payload — all profiles + the provider catalog."""

    collation: AIProfileRead
    alert: AIProfileRead
    scrape: AIProfileRead
    embeddings: AIProfileRead
    # CI Scientists Live text roles (DOCS 17 §3.1).
    event_structuring: AIProfileRead
    event_exec_summary: AIProfileRead
    providers: list[str]
    embedding_providers: list[str]

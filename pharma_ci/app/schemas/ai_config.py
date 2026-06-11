"""Schemas for the AI model configuration API."""
from __future__ import annotations

from pydantic import BaseModel, Field

# Native providers. Any OpenAI-compatible model (Kimi/Moonshot, Groq,
# OpenRouter, Together, a local vLLM, …) is reached by picking ``openai`` and
# setting a custom ``endpoint`` (base URL) + that provider's API key.
VALID_PROVIDERS = {"openai", "ollama", "anthropic", "gemini", "deepseek"}
VALID_PROFILES = {"collation", "alert", "scrape"}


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
    providers: list[str]

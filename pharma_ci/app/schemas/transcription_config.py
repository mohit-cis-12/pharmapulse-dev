"""Schemas for the transcription (AUDIO) engine settings API (DOCS 17 §9)."""
from __future__ import annotations

from pydantic import BaseModel, Field

TRANSCRIPTION_ROLES = {"primary", "live"}


class TranscriptionRoleRead(BaseModel):
    """One role's active engine config as returned to the UI (key never leaked)."""

    role: str
    engine: str
    model: str
    endpoint: str = ""
    fallback_engine: str | None = None
    params: dict = Field(default_factory=dict)
    has_api_key: bool = False


class TranscriptionSettingsRead(BaseModel):
    primary: TranscriptionRoleRead
    live: TranscriptionRoleRead
    engines: dict          # ENGINE_MATRIX (per-role valid engines)
    models: dict           # curated model options per engine
    labels: dict
    cost_rates: dict


class TranscriptionRoleUpdate(BaseModel):
    engine: str = Field(..., min_length=1, max_length=32)
    model: str = Field("", max_length=128)
    endpoint: str = Field("", max_length=512)
    fallback_engine: str | None = Field(None, max_length=32)
    params: dict = Field(default_factory=dict)
    # "" keeps the stored key, "__CLEAR__" wipes it, else replace (mirrors ai_config).
    api_key: str = Field("", max_length=1024)


class TranscriptionProbeResult(BaseModel):
    ok: bool
    detail: str
    engine: str
    latency_ms: int | None = None

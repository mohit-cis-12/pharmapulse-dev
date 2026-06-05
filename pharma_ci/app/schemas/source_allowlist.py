"""Schemas for the global trusted-source allowlist API."""
from __future__ import annotations

from pydantic import BaseModel, Field


class SourceAllowlistRead(BaseModel):
    """The global trusted-source allowlist as returned to the UI."""

    enabled: bool
    patterns: list[str]


class SourceAllowlistUpdate(BaseModel):
    """Payload to update the global trusted-source allowlist."""

    enabled: bool = True
    patterns: list[str] = Field(default_factory=list)

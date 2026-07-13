"""Schemas for the AI model configuration API."""
from __future__ import annotations

from pydantic import BaseModel, Field

from app.claude_subscription import MODELS as CLAUDE_SUB_MODELS
from app.claude_subscription import PROVIDER as CLAUDE_SUB

# Native providers. Any OpenAI-compatible model (Kimi/Moonshot, Groq,
# OpenRouter, Together, a local vLLM, …) is reached by picking ``openai`` and
# setting a custom ``endpoint`` (base URL) + that provider's API key.
#
# ``claude_subscription`` is the odd one out: not an API at all, but a
# ``claude -p`` subprocess billed to a personal Pro/Max plan. It is confined to
# the profiles in ``SUBSCRIPTION_PROFILES`` below.
VALID_PROVIDERS = {"openai", "ollama", "anthropic", "gemini", "deepseek", CLAUDE_SUB}

# The ONLY profiles allowed to run on the subscription. `document` is one
# human-clicked call per deliverable. The others are the opposite of that:
# `collation` runs on every ingested article, `alert` is the default profile of
# classify_json() (so it fires inside every enrich_article via catalyst_extract /
# entity_intel), and the event_* / scrape profiles are bulk paths. Any of them on
# a consumer plan would exhaust the 5-hour window and read exactly like the
# automated-backend abuse the plan's terms prohibit. Enforced in the PUT, not just
# hidden in the dropdown.
SUBSCRIPTION_PROFILES = {"document"}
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
    # The client-ready branded .docx (skills_runtime). Split from `alert` so the
    # subscription toggle can move the DELIVERABLE without dragging the per-article
    # extractors and the agent along with it. See app.llm.PROFILE_DOCUMENT.
    "document",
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


class AIProfileTestResult(BaseModel):
    """Result of the Test-connection button.

    For the subscription backend this is the ONLY way to find out — before a
    client deliverable depends on it — that the CLI is present *in the container*
    and the token is live. ``api_key_scrubbed`` reports the invariant that makes
    the billing claim true (no ANTHROPIC_* credential reached the child process).
    """

    ok: bool
    state: str  # verified | auth | rate_limit | cli_missing | not_configured | failed
    detail: str = ""
    provider: str = ""
    model: str = ""
    cli_version: str = ""
    latency_ms: int = 0
    api_key_scrubbed: bool = True
    reported_cost_usd: float = 0.0


class AISettingsRead(BaseModel):
    """The full AI settings payload — all profiles + the provider catalog."""

    collation: AIProfileRead
    alert: AIProfileRead
    scrape: AIProfileRead
    embeddings: AIProfileRead
    # CI Scientists Live text roles (DOCS 17 §3.1).
    event_structuring: AIProfileRead
    event_exec_summary: AIProfileRead
    # The client-ready .docx — the only profile that may run on the subscription.
    document: AIProfileRead
    providers: list[str]
    embedding_providers: list[str]
    # Which profiles the UI may offer the subscription toggle on, and the models
    # that backend accepts — so the frontend never hardcodes either.
    subscription_profiles: list[str]
    subscription_models: list[str]

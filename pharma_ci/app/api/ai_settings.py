"""AI model configuration API.

Lets the in-app AI Settings page read and change which provider/model each
of the two backend AI processes uses:

* ``collation`` — relevance gate + article enrichment.
* ``alert``     — Trigger-Alert template generation.

Changes are written to ``ai_model_configs`` and take effect on the next
article / alert with no worker restart (``app.llm.resolve_profile`` reads the
row per call).
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.database import get_db
from app.dependencies import require_permission
from app.llm import resolve_profile
from app.models.ai_config import AIModelConfig
from app.schemas.ai_config import (
    EMBEDDING_PROVIDERS,
    VALID_PROFILES,
    VALID_PROVIDERS,
    AIProfileRead,
    AIProfileUpdate,
    AISettingsRead,
)

router = APIRouter(prefix="/ai-settings", tags=["ai-settings"])

# Sentinel a client sends in api_key to explicitly clear a stored key.
_CLEAR_KEY = "__CLEAR__"


def _profile_read(profile: str) -> AIProfileRead:
    """Resolve a profile (DB row or env default) into the UI-safe shape."""
    cfg = resolve_profile(profile)
    return AIProfileRead(
        profile=profile,
        provider=cfg["provider"],
        model=cfg["model"],
        endpoint=cfg.get("endpoint") or "",
        has_api_key=bool((cfg.get("api_key") or "").strip()),
    )


@router.get("", response_model=AISettingsRead)
def get_ai_settings() -> AISettingsRead:
    """Return the active configuration for both AI profiles."""
    return AISettingsRead(
        collation=_profile_read("collation"),
        alert=_profile_read("alert"),
        scrape=_profile_read("scrape"),
        embeddings=_profile_read("embeddings"),
        event_structuring=_profile_read("event_structuring"),
        event_exec_summary=_profile_read("event_exec_summary"),
        providers=sorted(VALID_PROVIDERS),
        embedding_providers=sorted(EMBEDDING_PROVIDERS),
    )


@router.put(
    "/{profile}",
    response_model=AIProfileRead,
    dependencies=[Depends(require_permission("config.ai_models"))],
)
def update_ai_profile(
    profile: str,
    payload: AIProfileUpdate,
    db: Session = Depends(get_db),
) -> AIProfileRead:
    """Update one AI profile (any key in ``VALID_PROFILES``)."""
    profile = profile.strip().lower()
    if profile not in VALID_PROFILES:
        raise HTTPException(status_code=404, detail=f"Unknown profile: {profile}")

    provider = payload.provider.strip().lower()
    # Embeddings use a different provider catalog than chat LLMs (Voyage is
    # embeddings-only; the chat providers can't embed). Validate per profile.
    allowed = EMBEDDING_PROVIDERS if profile == "embeddings" else VALID_PROVIDERS
    if provider not in allowed:
        raise HTTPException(
            status_code=422,
            detail=f"Unknown provider: {provider}. Valid: {sorted(allowed)}",
        )

    row = db.get(AIModelConfig, profile)
    if row is None:
        row = AIModelConfig(profile=profile)
        db.add(row)

    row.provider = provider
    row.model = payload.model.strip()
    row.endpoint = payload.endpoint.strip()

    # api_key handling: "" = leave untouched, sentinel = clear, else replace.
    incoming_key = payload.api_key.strip()
    if incoming_key == _CLEAR_KEY:
        row.api_key = None
    elif incoming_key:
        row.api_key = incoming_key

    db.commit()
    return _profile_read(profile)

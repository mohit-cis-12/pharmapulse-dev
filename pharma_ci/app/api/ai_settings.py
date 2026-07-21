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

from app import claude_subscription
from app.crypto import CryptoError, encrypt_secret
from app.database import get_db
from app.dependencies import get_current_user, require_permission
from app.llm import resolve_profile
from app.models.ai_config import AIModelConfig
from app.schemas.ai_config import (
    CLAUDE_SUB,
    CLAUDE_SUB_MODELS,
    EMBEDDING_PROVIDERS,
    SUBSCRIPTION_PROFILES,
    VALID_PROFILES,
    VALID_PROVIDERS,
    AIProfileRead,
    AIProfileTestResult,
    AIProfileUpdate,
    AISettingsRead,
)

# Router-level auth: the GET routes here had none, and with no global auth
# middleware in app.main that made them anonymously readable over the public
# tunnel. Write routes keep their stricter require_* dependency on top.
router = APIRouter(
    prefix="/ai-settings",
    tags=["ai-settings"],
    dependencies=[Depends(get_current_user)],
)

# Sentinel a client sends in api_key to explicitly clear a stored key.
_CLEAR_KEY = "__CLEAR__"


def _own_api_key(profile: str) -> bool:
    """Does THIS profile's own row hold a credential?

    Not the same question as ``resolve_profile(...)["api_key"]``: the `document`
    profile INHERITS the alert profile until it is configured, so the resolved dict
    carries the alert profile's key. Reporting that as ``has_api_key`` would tell
    the operator "a token is saved" when no subscription token exists at all — and
    the Save would then write a row with no token.
    """
    try:
        from app.database import SessionLocal

        with SessionLocal() as db:
            row = db.get(AIModelConfig, profile)
            return bool(row is not None and (row.api_key or "").strip())
    except Exception:  # noqa: BLE001 — a UI hint, never worth a 500
        return False


def _profile_read(profile: str) -> AIProfileRead:
    """Resolve a profile (DB row or env default) into the UI-safe shape."""
    cfg = resolve_profile(profile)
    return AIProfileRead(
        profile=profile,
        provider=cfg["provider"],
        model=cfg["model"],
        endpoint=cfg.get("endpoint") or "",
        has_api_key=_own_api_key(profile),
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
        document=_profile_read("document"),
        providers=sorted(VALID_PROVIDERS),
        embedding_providers=sorted(EMBEDDING_PROVIDERS),
        subscription_profiles=sorted(SUBSCRIPTION_PROFILES),
        subscription_models=list(CLAUDE_SUB_MODELS),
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

    # ── Subscription guardrails ───────────────────────────────────────────────
    # The UI only offers the toggle on the document card, but the dropdown is not
    # a security boundary — a stray PUT must not be able to point the per-article
    # ingestion lane at a personal Pro/Max plan.
    if provider == CLAUDE_SUB:
        if profile not in SUBSCRIPTION_PROFILES:
            raise HTTPException(
                status_code=422,
                detail=(
                    f"The Claude subscription backend is only allowed on "
                    f"{sorted(SUBSCRIPTION_PROFILES)} — not '{profile}'. It runs one CLI "
                    "process per call, so a high-volume profile (collation runs on every "
                    "article; alert also drives the per-article catalyst/entity extractors) "
                    "would exhaust your plan's usage window and read as automated abuse."
                ),
            )
        if payload.model.strip() not in CLAUDE_SUB_MODELS:
            raise HTTPException(
                status_code=422,
                detail=(
                    f"Unsupported model for the Claude subscription: {payload.model!r}. "
                    f"Valid: {sorted(CLAUDE_SUB_MODELS)}. (The document profile inherits the "
                    "alert profile's model until you change it — an OpenAI id reaching "
                    "`claude --model` would silently resolve to some plan default.)"
                ),
            )

    row = db.get(AIModelConfig, profile)
    if row is None:
        row = AIModelConfig(profile=profile)
        db.add(row)

    previous_provider = (row.provider or "").strip().lower()
    row.provider = provider
    row.model = payload.model.strip()
    row.endpoint = payload.endpoint.strip()

    # api_key handling: "" = leave untouched, sentinel = clear, else replace.
    # For claude_subscription this column holds the `claude setup-token` OAuth
    # token rather than an API key — same storage contract as every other
    # provider's key, so it can be set from the UI without a container rebuild.
    incoming_key = payload.api_key.strip()
    if incoming_key == _CLEAR_KEY:
        row.api_key = None
    elif incoming_key:
        # Encrypt at rest (app.crypto). The sentinel branch above short-circuits, so
        # encrypt_secret never sees "__CLEAR__". A missing ENCRYPTION_KEY raises here
        # rather than silently persisting plaintext — surface it as an actionable 500
        # instead of a bare unhandled exception on the first Save click.
        try:
            row.api_key = encrypt_secret(incoming_key)
        except CryptoError as exc:
            raise HTTPException(
                status_code=500,
                detail="ENCRYPTION_KEY is not configured — set it in .env before saving an API key.",
            ) from exc
    elif previous_provider and previous_provider != provider:
        # PROVIDER CHANGED AND NO NEW CREDENTIAL SUPPLIED → wipe the stored one.
        # "Leave untouched" is right for a re-save on the same provider, but across
        # a provider switch it is a credential-disclosure bug: this one column is
        # shared by every provider, and _effective_key returns it verbatim whatever
        # the provider is. Toggling Document Generation off the Claude subscription
        # would otherwise send your Anthropic OAuth token to DeepSeek/OpenAI as
        # their bearer token; the reverse would export a DeepSeek key as
        # CLAUDE_CODE_OAUTH_TOKEN. Blank it and fall back to the env key instead.
        row.api_key = None

    db.commit()
    return _profile_read(profile)


@router.post(
    "/{profile}/test",
    response_model=AIProfileTestResult,
    dependencies=[Depends(require_permission("config.ai_models"))],
)
def test_ai_profile(profile: str) -> AIProfileTestResult:
    """Round-trip the profile's configured backend. Never raises.

    Exists mainly for the subscription backend, where the failure modes are
    invisible until a client deliverable needs it: the CLI missing *from the
    container* (a `claude` on the host proves nothing), a revoked token, or an
    exhausted 5-hour window. Runs a ~10-token prompt so testing doesn't itself
    eat the plan's quota.
    """
    profile = profile.strip().lower()
    if profile not in VALID_PROFILES:
        raise HTTPException(status_code=404, detail=f"Unknown profile: {profile}")

    cfg = resolve_profile(profile)
    if cfg["provider"] != CLAUDE_SUB:
        # Nothing to prove for the SDK providers — a bad key surfaces immediately
        # on the next call, and probing them would spend real credits.
        return AIProfileTestResult(
            ok=True,
            state="not_applicable",
            provider=cfg["provider"],
            model=cfg["model"],
            detail=(
                f"{cfg['provider']} is a standard API provider — billed to its API key. "
                "Connection testing only applies to the Claude subscription backend."
            ),
        )

    result = claude_subscription.probe(cfg)
    return AIProfileTestResult(provider=CLAUDE_SUB, **result)

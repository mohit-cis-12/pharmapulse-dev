"""CI Scientists Live — AUDIO transcription-engine settings API (DOCS 17 §9).

Sibling to /ai-settings but for the AUDIO modality (a separate table + registry).
Read-open GET; PUT/test gated on the existing ``config.ai_models`` permission.
Keys are never returned — only ``has_api_key``. Per-call resolution means a change
takes effect on the next capture with no worker restart.
"""
from __future__ import annotations

import time

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.crypto import CryptoError, encrypt_secret
from app.database import get_db
from app.dependencies import get_current_user, require_permission
from app.live.engines import (
    COST_RATES_USD_PER_HR, ENGINE_LABELS, ENGINE_MATRIX, TRANSCRIPTION_MODEL_OPTIONS,
)
from app.live.transcription import (
    _effective_transcription_key, _transcription_defaults, build_engine,
)
from app.models.transcription_config import TranscriptionConfig
from app.schemas.transcription_config import (
    TRANSCRIPTION_ROLES,
    TranscriptionProbeResult,
    TranscriptionRoleRead,
    TranscriptionRoleUpdate,
    TranscriptionSettingsRead,
)

# Router-level auth: the GET routes here had none, and with no global auth
# middleware in app.main that made them anonymously readable over the public
# tunnel. Write routes keep their stricter require_* dependency on top.
router = APIRouter(
    prefix="/transcription-settings",
    tags=["transcription-settings"],
    dependencies=[Depends(get_current_user)],
)

_CLEAR_KEY = "__CLEAR__"


def _role_read(db: Session, role: str) -> TranscriptionRoleRead:
    row = db.get(TranscriptionConfig, role)
    if row is not None:
        engine = (row.engine or "").strip().lower()
        return TranscriptionRoleRead(
            role=role, engine=engine, model=row.model or "",
            endpoint=row.endpoint or "", fallback_engine=row.fallback_engine,
            params=dict(row.params or {}),
            has_api_key=bool(_effective_transcription_key(engine, row.api_key).strip()),
        )
    d = _transcription_defaults(role)
    return TranscriptionRoleRead(
        role=role, engine=d["engine"], model=d["model"], endpoint="",
        fallback_engine=None, params={},
        has_api_key=bool(_effective_transcription_key(d["engine"], "").strip()),
    )


@router.get("", response_model=TranscriptionSettingsRead)
def get_transcription_settings(db: Session = Depends(get_db)) -> TranscriptionSettingsRead:
    return TranscriptionSettingsRead(
        primary=_role_read(db, "primary"),
        live=_role_read(db, "live"),
        engines=ENGINE_MATRIX,
        models=TRANSCRIPTION_MODEL_OPTIONS,
        labels=ENGINE_LABELS,
        cost_rates=COST_RATES_USD_PER_HR,
    )


def _validate_role_engine(role: str, engine: str) -> str:
    if role not in TRANSCRIPTION_ROLES:
        raise HTTPException(status_code=404, detail=f"Unknown role: {role}")
    e = (engine or "").strip().lower()
    if e not in set(ENGINE_MATRIX.get(role, [])):
        raise HTTPException(
            status_code=422,
            detail=f"Engine {e!r} not valid for role {role}. Valid: {ENGINE_MATRIX.get(role, [])}",
        )
    return e


@router.put(
    "/{role}",
    response_model=TranscriptionRoleRead,
    dependencies=[Depends(require_permission("config.ai_models"))],
)
def update_transcription_role(
    role: str, payload: TranscriptionRoleUpdate, db: Session = Depends(get_db),
) -> TranscriptionRoleRead:
    role = role.strip().lower()
    engine = _validate_role_engine(role, payload.engine)
    if payload.fallback_engine:
        fb = payload.fallback_engine.strip().lower()
        if fb not in set(ENGINE_MATRIX.get(role, [])) and fb != "faster_whisper":
            raise HTTPException(status_code=422, detail=f"Invalid fallback_engine {fb!r}")

    row = db.get(TranscriptionConfig, role)
    if row is None:
        row = TranscriptionConfig(role=role)
        db.add(row)
    row.engine = engine
    row.model = payload.model.strip() or engine
    row.endpoint = payload.endpoint.strip() or None
    row.fallback_engine = (payload.fallback_engine or None)
    row.params = payload.params or {}

    incoming = payload.api_key.strip()
    if incoming == _CLEAR_KEY:
        row.api_key = None
    elif incoming:
        # Encrypt at rest (app.crypto), same contract as ai_settings. A missing
        # ENCRYPTION_KEY surfaces as an actionable 500 rather than silently storing
        # plaintext or a bare unhandled exception.
        try:
            row.api_key = encrypt_secret(incoming)
        except CryptoError as exc:
            raise HTTPException(
                status_code=500,
                detail="ENCRYPTION_KEY is not configured — set it in .env before saving an API key.",
            ) from exc
    db.commit()
    return _role_read(db, role)


@router.post(
    "/{role}/test",
    response_model=TranscriptionProbeResult,
    dependencies=[Depends(require_permission("config.ai_models"))],
)
def test_transcription_role(role: str, payload: TranscriptionRoleUpdate) -> TranscriptionProbeResult:
    """Test the UNSAVED form values (not persisted). MVP probe = availability
    (key configured / engine installed); a full round-trip validates at capture time."""
    role = role.strip().lower()
    engine = _validate_role_engine(role, payload.engine)
    resolved = {"engine": engine, "model": payload.model.strip() or "",
                "api_key": payload.api_key.strip() if payload.api_key.strip() != _CLEAR_KEY else "",
                "endpoint": payload.endpoint.strip(), "params": payload.params or {}}
    t0 = time.time()
    try:
        eng = build_engine(engine, resolved)
        ok, detail = eng.is_available()
    except Exception as exc:  # noqa: BLE001
        ok, detail = False, str(exc)
    # never leak anything key-shaped
    if len(detail) > 200:
        detail = detail[:200]
    return TranscriptionProbeResult(ok=ok, detail=detail, engine=engine,
                                    latency_ms=int((time.time() - t0) * 1000))

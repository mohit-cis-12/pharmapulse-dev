"""Admin feature-flags API — toggle the scaling-plan flags from the UI (no .env edit, no restart).

GET    /admin/feature-flags            — every flag with its effective value + source (override/env)
PUT    /admin/feature-flags/{key}      — {enabled: bool} set a runtime override
DELETE /admin/feature-flags/{key}      — clear the override → revert to the env default

Admin-gated. The override is read at request/task runtime (short-TTL cached) so it takes effect within
seconds; flags marked ``restart_required`` (read at process/beat startup) need a worker/beat restart.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app import feature_flags
from app.audit import record
from app.database import get_db
from app.dependencies import require_admin

router = APIRouter(prefix="/admin/feature-flags", tags=["feature-flags"])


class FlagItem(BaseModel):
    key: str
    label: str
    group: str
    description: str
    restart_required: bool
    enabled: bool
    env_default: bool
    source: str            # 'override' | 'env'
    updated_by: str | None = None
    updated_at: str | None = None


class FlagPatch(BaseModel):
    enabled: bool


@router.get("", response_model=list[FlagItem])
def list_feature_flags(db: Session = Depends(get_db), _admin=Depends(require_admin)) -> list[FlagItem]:
    return [FlagItem(**f) for f in feature_flags.effective_flags(db)]


@router.put("/{key}", response_model=list[FlagItem])
def set_feature_flag(key: str, payload: FlagPatch, db: Session = Depends(get_db),
                     admin=Depends(require_admin)) -> list[FlagItem]:
    try:
        feature_flags.set_flag(db, key, payload.enabled, updated_by=getattr(admin, "email", None))
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    record(db, admin, "feature_flag.set", target=key, detail=f"enabled={payload.enabled}")
    return [FlagItem(**f) for f in feature_flags.effective_flags(db)]


@router.delete("/{key}", response_model=list[FlagItem])
def clear_feature_flag(key: str, db: Session = Depends(get_db),
                       admin=Depends(require_admin)) -> list[FlagItem]:
    feature_flags.clear_flag(db, key)
    record(db, admin, "feature_flag.clear", target=key, detail="revert to env default")
    return [FlagItem(**f) for f in feature_flags.effective_flags(db)]

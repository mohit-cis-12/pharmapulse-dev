"""Alert rules API (slice 3.2 — P039-S001/S012 + P043).

  * GET    /alert-rules               — my rules + system rules
  * POST   /alert-rules               — create a rule (admins may create system rules)
  * PATCH  /alert-rules/{id}          — edit conditions / urgency / enable-disable
  * DELETE /alert-rules/{id}          — own rules only; system rules can be
                                        disabled, never deleted
  * POST   /alert-rules/preview       — "would have fired N times in 30d" for a
                                        (possibly unsaved) rule — the
                                        preview-before-enable surface
  * POST   /alert-rules/sweep         — admin: run the hourly sweep now
  * POST   /alert-rules/flush-digest  — admin: run the daily flush now

Ownership mirrors monitors.py: rows are keyed to ``owner_user_id`` and every
read/mutation filters by the auth user. The twist here is system rules
(``owner_user_id IS NULL``): visible to everyone, managed only by admins.
"""
from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import delete, or_, select
from sqlalchemy.orm import Session

from app.alert_rules import SOURCES, flush_digest, preview, sweep
from app.database import get_db
from app.dependencies import get_current_user, require_admin
from app.entitlements import ALL, get_visible_indications
from app.models.alert_rules import AlertDigestItem, AlertRule
from app.models.user import User, UserRole

router = APIRouter(prefix="/alert-rules", tags=["alert-rules"])

_URGENCIES = {"immediate", "digest"}
_CONDITION_KEYS = {"min_materiality", "terminal_only", "indications", "fields"}


# ----------------------------- schemas -------------------------------------
class AlertRuleCreate(BaseModel):
    name: str
    source: str
    conditions: dict = Field(default_factory=dict)
    urgency: str = "digest"
    channels: list = Field(default_factory=list)
    enabled: bool = True
    # Admins only: create the rule as a SYSTEM rule (owner NULL).
    is_system: bool = False


class AlertRuleUpdate(BaseModel):
    name: str | None = None
    conditions: dict | None = None
    urgency: str | None = None
    channels: list | None = None
    enabled: bool | None = None


class AlertRulePreviewBody(BaseModel):
    source: str
    conditions: dict = Field(default_factory=dict)
    days: int = Field(default=30, ge=1, le=365)


# ----------------------------- helpers -------------------------------------
def _validate_source(source: str) -> None:
    if source not in SOURCES:
        raise HTTPException(
            status_code=422,
            detail=f"Unknown source {source!r} (known: {', '.join(SOURCES)})",
        )


def _validate_conditions(conditions: dict) -> None:
    """422 on unknown keys or wrong types — a typo'd condition silently
    matching everything (or nothing) is worse than an error."""
    unknown = set(conditions) - _CONDITION_KEYS
    if unknown:
        raise HTTPException(
            status_code=422,
            detail=(
                f"Unknown condition key(s): {', '.join(sorted(unknown))} "
                f"(known: {', '.join(sorted(_CONDITION_KEYS))})"
            ),
        )
    mm = conditions.get("min_materiality")
    if mm is not None and (isinstance(mm, bool) or not isinstance(mm, int) or not 0 <= mm <= 100):
        raise HTTPException(status_code=422, detail="min_materiality must be an integer 0-100")
    to = conditions.get("terminal_only")
    if to is not None and not isinstance(to, bool):
        raise HTTPException(status_code=422, detail="terminal_only must be a boolean")
    for key in ("indications", "fields"):
        val = conditions.get(key)
        if val is None:
            continue
        if not isinstance(val, list) or not all(isinstance(v, str) for v in val):
            raise HTTPException(status_code=422, detail=f"{key} must be a list of strings")


def _validate_urgency(urgency: str) -> None:
    if urgency not in _URGENCIES:
        raise HTTPException(
            status_code=422, detail=f"urgency must be one of {sorted(_URGENCIES)}"
        )


def _rule_dict(r: AlertRule) -> dict:
    return {
        "id": str(r.id),
        "owner_user_id": str(r.owner_user_id) if r.owner_user_id else None,
        "is_system": r.owner_user_id is None,
        "name": r.name,
        "source": r.source,
        "conditions": r.conditions or {},
        "urgency": r.urgency,
        "channels": r.channels or [],
        "enabled": r.enabled,
        "last_swept_at": r.last_swept_at,
        "created_at": r.created_at,
    }


def _visible_rule(db: Session, user: User, rule_id: uuid.UUID) -> AlertRule:
    """A rule the user may see: their own, or a system rule."""
    r = db.get(AlertRule, rule_id)
    if r is None or (r.owner_user_id is not None and r.owner_user_id != user.id):
        raise HTTPException(status_code=404, detail="Alert rule not found")
    return r


def _editable_rule(db: Session, user: User, rule_id: uuid.UUID) -> AlertRule:
    """A rule the user may mutate: their own; system rules need admin."""
    r = _visible_rule(db, user, rule_id)
    if r.owner_user_id is None and user.role != UserRole.admin:
        raise HTTPException(
            status_code=403, detail="System rules are managed by admins."
        )
    return r


# ----------------------------- endpoints ------------------------------------
@router.get("")
def list_alert_rules(
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> list[dict]:
    rows = db.execute(
        select(AlertRule)
        .where(or_(AlertRule.owner_user_id == user.id, AlertRule.owner_user_id.is_(None)))
        .order_by(AlertRule.created_at.asc())
    ).scalars().all()
    return [_rule_dict(r) for r in rows]


@router.post("")
def create_alert_rule(
    body: AlertRuleCreate,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> dict:
    _validate_source(body.source)
    _validate_urgency(body.urgency)
    _validate_conditions(body.conditions)
    if body.is_system and user.role != UserRole.admin:
        raise HTTPException(
            status_code=403, detail="Only admins can create system rules."
        )
    r = AlertRule(
        owner_user_id=None if body.is_system else user.id,
        name=body.name.strip() or "Untitled rule",
        source=body.source,
        conditions=body.conditions,
        urgency=body.urgency,
        channels=body.channels or [],
        enabled=body.enabled,
    )
    db.add(r)
    db.commit()
    db.refresh(r)
    return _rule_dict(r)


@router.patch("/{rule_id}")
def update_alert_rule(
    rule_id: uuid.UUID,
    body: AlertRuleUpdate,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> dict:
    r = _editable_rule(db, user, rule_id)
    if body.name is not None:
        r.name = body.name.strip() or r.name
    if body.conditions is not None:
        _validate_conditions(body.conditions)
        r.conditions = body.conditions
    if body.urgency is not None:
        _validate_urgency(body.urgency)
        r.urgency = body.urgency
    if body.channels is not None:
        r.channels = body.channels
    if body.enabled is not None:
        r.enabled = body.enabled
    db.commit()
    db.refresh(r)
    return _rule_dict(r)


@router.delete("/{rule_id}")
def delete_alert_rule(
    rule_id: uuid.UUID,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> dict:
    r = _visible_rule(db, user, rule_id)
    if r.owner_user_id is None:
        raise HTTPException(
            status_code=403,
            detail="System rules can be disabled, not deleted.",
        )
    # Digest items reference the rule logically (no FK) — clean them up.
    db.execute(delete(AlertDigestItem).where(AlertDigestItem.rule_id == r.id))
    db.delete(r)
    db.commit()
    return {"deleted": str(rule_id)}


@router.post("/preview")
def preview_alert_rule(
    body: AlertRulePreviewBody,
    db: Session = Depends(get_db),
    _user: User = Depends(get_current_user),
    visible=Depends(get_visible_indications),
) -> dict:
    """Backtest a rule definition (saved or not) against the last N days —
    'this rule would have fired {count} times'. No side effects.

    The response includes real `sample` summaries drawn from TrialChange/Catalyst rows, and
    the caller chooses the indications to match — with an empty list meaning "match any".
    That made this a read oracle for feeds the caller is not entitled to, bypassing the
    row-level scoping applied everywhere else. The requested set is therefore intersected
    with the entitlement, and an unspecified set defaults to the entitlement rather than to
    everything.
    """
    _validate_source(body.source)
    _validate_conditions(body.conditions)
    conditions = dict(body.conditions)
    if visible is not ALL:
        requested = {str(i).upper() for i in (conditions.get("indications") or [])}
        conditions["indications"] = sorted(
            (requested & set(visible)) if requested else set(visible)
        )
    return preview(
        db, {"source": body.source, "conditions": conditions}, days=body.days
    )


@router.post("/sweep")
def sweep_now(
    db: Session = Depends(get_db),
    _admin: User = Depends(require_admin),
) -> dict:
    """Admin/test hook: run the hourly sweep immediately."""
    return sweep(db)


@router.post("/flush-digest")
def flush_digest_now(
    db: Session = Depends(get_db),
    _admin: User = Depends(require_admin),
) -> dict:
    """Admin/test hook: run the daily digest flush immediately."""
    return flush_digest(db)

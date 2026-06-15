"""Onboarding API (P5-C4/C5/C3) — activate an indication + roll a failed one back.

  POST /therapy-areas/{key}/activate   — go live: enable + (optional) ct_gov_query, draft→backfilling,
                                         enqueue the immediate landscape backfill (admin)
  POST /therapy-areas/{key}/rollback   — recover a failed onboarding back to draft (admin)
  GET  /therapy-areas/{key}/onboarding — current onboarding_status + the valid next states (admin)

The state-machine guarantees (app.onboarding) keep an indication from ever being half-live; the
backfill task (workers.onboarding_tasks) makes "live in minutes" true. Config-draft promotion (the
AI-seeding half of activation) lands with the P5 B-group.
"""
from __future__ import annotations

from fastapi import APIRouter, Body, Depends, HTTPException
from sqlalchemy.orm import Session

from app import onboarding
from app.database import get_db
from app.dependencies import require_admin

router = APIRouter(prefix="/therapy-areas", tags=["onboarding"])


@router.get("/{key}/onboarding")
def onboarding_status(key: str, db: Session = Depends(get_db), _admin=Depends(require_admin)) -> dict:
    try:
        cur = onboarding.current_status(db, key)
    except onboarding.UnknownFeed:
        raise HTTPException(status_code=404, detail=f"no therapy_area {key!r}")
    return {"key": key, "onboarding_status": cur,
            "valid_next": sorted(onboarding.VALID_TRANSITIONS.get(cur, set()))}


@router.post("/{key}/activate")
def activate_indication(
    key: str,
    ct_gov_query: str | None = Body(default=None, embed=True),
    db: Session = Depends(get_db),
    _admin=Depends(require_admin),
) -> dict:
    """Atomically enable + transition draft→backfilling, then enqueue the immediate backfill."""
    try:
        state = onboarding.activate(db, key, ct_gov_query=ct_gov_query)
        db.commit()
    except onboarding.UnknownFeed:
        raise HTTPException(status_code=404, detail=f"no therapy_area {key!r}")
    except onboarding.InvalidTransition as e:
        raise HTTPException(status_code=409, detail=str(e))
    # enqueue the immediate landscape backfill (C5) — best-effort (broker may be down in some envs)
    try:
        from workers.onboarding_tasks import onboarding_backfill
        onboarding_backfill.apply_async(args=(key,))
        enqueued = True
    except Exception:  # noqa: BLE001
        enqueued = False
    return {"key": key, "onboarding_status": state, "backfill_enqueued": enqueued}


@router.post("/{key}/rollback")
def rollback_indication(key: str, db: Session = Depends(get_db), _admin=Depends(require_admin)) -> dict:
    """Return a failed onboarding cleanly to draft (no half-live state)."""
    try:
        state = onboarding.rollback(db, key)
        db.commit()
    except onboarding.UnknownFeed:
        raise HTTPException(status_code=404, detail=f"no therapy_area {key!r}")
    except onboarding.InvalidTransition as e:
        raise HTTPException(status_code=409, detail=str(e))
    return {"key": key, "onboarding_status": state}

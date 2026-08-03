"""Curated event-history builder + analyst-in-the-loop validation (T4).

* ``build_event_history`` — aggregate + dedupe the structured event streams the
  platform already produces (signals, past catalysts, trial changes) into one
  canonical ``CuratedEvent`` timeline. Idempotent upsert by ``dedup_key`` that
  PRESERVES analyst validation across rebuilds.
* ``validate_event`` — an analyst confirms / corrects / flags an event (audited).
* ``resolve_prediction_manual`` — an analyst sets a prediction's real outcome →
  scores its Brier and feeds the calibration track record (the compounding loop).
"""
from __future__ import annotations

import logging
from datetime import date, datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.event import CuratedEvent
from app.models.forecast import Prediction
from app.models.intelligence import Catalyst, Signal
from app.models.trial_change import TrialChange

logger = logging.getLogger(__name__)

_VALID_ACTIONS = {"confirm": "confirmed", "correct": "corrected", "flag": "flagged"}


def _upsert(db: Session, row: dict) -> bool:
    """Insert a CuratedEvent, or refresh facts while PRESERVING validation. Returns True if new."""
    existing = db.execute(
        select(CuratedEvent).where(CuratedEvent.dedup_key == row["dedup_key"])
    ).scalars().first()
    if existing is None:
        db.add(CuratedEvent(**row))
        return True
    # refresh the derived facts but never clobber a human validation
    for k, v in row.items():
        if k in ("dedup_key", "validation_status", "validated_by", "validated_at", "validation_note"):
            continue
        setattr(existing, k, v)
    return False


def build_event_history(db: Session, indication: str | None = None, *, signal_min: float = 4.0) -> dict:
    """Aggregate signals + past catalysts + material trial changes into the timeline."""
    made = 0
    today = date.today()

    # 1. high-value signals (the 'what changed' engine)
    sconds = [Signal.score >= signal_min]
    if indication:
        sconds.append(Signal.indication == indication)
    for s in db.execute(select(Signal).where(*sconds)).scalars():
        made += _upsert(db, {
            "event_date": s.detected_at.date() if s.detected_at else today,
            "event_type": "signal", "company": s.entity_value, "asset": s.asset,
            "indication": s.indication, "title": s.title, "magnitude": f"score {s.score}",
            "so_what": s.why, "source_kind": "signal", "source_ref": str(s.id), "url": s.url,
            "confidence": None, "dedup_key": f"sig:{s.id}",
        })

    # 2. catalysts that have already occurred (realized events)
    cconds = [Catalyst.event_date < today]
    if indication:
        cconds.append(Catalyst.indication == indication)
    for c in db.execute(select(Catalyst).where(*cconds)).scalars():
        made += _upsert(db, {
            "event_date": c.event_date, "event_type": c.catalyst_type or "other",
            "company": c.company, "asset": c.asset, "indication": c.indication,
            "title": c.title, "magnitude": None, "so_what": None,
            "source_kind": "catalyst", "source_ref": str(c.id), "url": c.url,
            "confidence": c.confidence, "dedup_key": f"cat:{c.id}",
        })

    # 3. material trial changes (graded, interpreted)
    tconds = [TrialChange.materiality >= 40]
    if indication:
        tconds.append(TrialChange.indication == indication)
    for ch in db.execute(select(TrialChange).where(*tconds)).scalars():
        made += _upsert(db, {
            "event_date": ch.version_to_date or today, "event_type": "trial_change",
            "company": ch.sponsor, "asset": ch.asset, "indication": ch.indication,
            "title": (ch.title or f"{ch.asset} {ch.field} change")[:500],
            "magnitude": ch.magnitude, "so_what": ch.so_what,
            "source_kind": "trial_change", "source_ref": str(ch.id),
            "url": f"https://clinicaltrials.gov/study/{ch.nct_id}" if ch.nct_id else None,
            "confidence": None, "dedup_key": f"tc:{ch.id}",
        })

    db.commit()
    return {"created": made}


def list_events(db: Session, *, visible, indication: str | None = None,
                event_type: str | None = None, validation: str | None = None,
                limit: int = 100) -> list[dict]:
    """The curated event timeline, scoped to `visible` (required, keyword-only).

    `visible` has no default on purpose: the caller must present an entitlement token, and
    `scope_query` raises on a missing one rather than falling through to a full-table read."""
    from app.scope_gateway import scope_query

    stmt = select(CuratedEvent).order_by(CuratedEvent.event_date.desc().nullslast())
    stmt = scope_query(stmt, "CuratedEvent", visible)
    if indication and indication.upper() != "ALL":
        stmt = stmt.where(CuratedEvent.indication == indication)
    if event_type:
        stmt = stmt.where(CuratedEvent.event_type == event_type)
    if validation:
        stmt = stmt.where(CuratedEvent.validation_status == validation)
    rows = db.execute(stmt.limit(limit)).scalars().all()
    return [{
        "id": str(e.id), "event_date": e.event_date.isoformat() if e.event_date else None,
        "event_type": e.event_type, "company": e.company, "asset": e.asset,
        "indication": e.indication, "title": e.title, "magnitude": e.magnitude,
        "so_what": e.so_what, "source_kind": e.source_kind, "url": e.url,
        "validation_status": e.validation_status,
        "validated_at": e.validated_at.isoformat() if e.validated_at else None,
        "validation_note": e.validation_note,
    } for e in rows]


def validate_event(db: Session, event_id: str, action: str, note: str | None, user, *, visible) -> dict:
    """Analyst confirms / corrects / flags an event (audited).

    Curation is a shared-data write, so the caller must hold the event's indication -- an
    out-of-entitlement event reports "not found", identically to a missing one."""
    from app.entitlements import ALL

    status = _VALID_ACTIONS.get((action or "").lower())
    if not status:
        return {"ok": False, "error": f"unknown action {action!r}"}
    e = db.get(CuratedEvent, event_id)
    if e is None:
        return {"ok": False, "error": "event not found"}
    if visible is not ALL and (e.indication or "") not in visible:
        return {"ok": False, "error": "event not found"}
    e.validation_status = status
    e.validated_by = getattr(user, "id", None)
    e.validated_at = datetime.now(timezone.utc)
    e.validation_note = (note or None)
    try:
        from app.audit import record

        record(db, user, "validate_event", target=str(event_id), detail=f"{action} — {note or ''}"[:240])
    except Exception:  # noqa: BLE001
        pass
    db.commit()
    return {"ok": True, "id": str(e.id), "validation_status": status}


def resolve_prediction_manual(db: Session, prediction_id: str, outcome: int, user) -> dict:
    """Analyst sets a prediction's real outcome → scores Brier, feeds calibration."""
    p = db.get(Prediction, prediction_id)
    if p is None:
        return {"ok": False, "error": "prediction not found"}
    outcome = 1 if int(outcome) >= 1 else 0
    prob = p.probability if p.probability is not None else (p.base_rate or 0.5)
    p.outcome = outcome
    p.outcome_label = "analyst-resolved"
    p.brier = round((prob - outcome) ** 2, 4)
    p.resolution_status = "resolved"
    p.resolved_at = datetime.now(timezone.utc)
    try:
        from app.audit import record

        record(db, user, "resolve_prediction", target=str(prediction_id), detail=f"outcome={outcome}")
    except Exception:  # noqa: BLE001
        pass
    db.commit()
    return {"ok": True, "id": str(p.id), "outcome": outcome, "brier": p.brier}

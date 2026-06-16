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

from app import config_drafts, onboarding, onboarding_generate
from app.competition_suggest import suggest_competition_groups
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


@router.post("/{key}/resync")
def resync_indication(key: str, db: Session = Depends(get_db), _admin=Depends(require_admin)) -> dict:
    """Re-run the landscape sync + trial-membership backfill for a LIVE indication NOW — e.g. right
    after editing its CT.gov query — instead of waiting for the next scheduled dispatcher cadence.
    Reuses the idempotent onboarding_backfill task (upserts); on a live indication a success is a
    live→live no-op and a FAILURE leaves it live (live→failed is not a valid edge, so it is swallowed —
    a re-sync can never knock a live feed to 'failed'). Onboarding a draft uses /activate instead."""
    try:
        cur = onboarding.current_status(db, key)
    except onboarding.UnknownFeed:
        raise HTTPException(status_code=404, detail=f"no therapy_area {key!r}")
    if cur != "live":
        raise HTTPException(
            status_code=409,
            detail=f"re-sync requires a 'live' indication, got {cur!r}; use activate to onboard a draft",
        )
    try:
        from workers.onboarding_tasks import onboarding_backfill
        onboarding_backfill.apply_async(args=(key,))
        enqueued = True
    except Exception:  # noqa: BLE001 — broker may be down in some envs; report it, don't 500
        enqueued = False
    return {"key": key, "onboarding_status": cur, "resync_enqueued": enqueued}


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


# ── P5-B5: draft generate / review / approve / reject (nothing live until approved) ──
def _draft_out(d) -> dict:
    return {"id": str(d.id), "indication_key": d.indication_key, "kind": d.kind,
            "payload": d.payload, "status": d.status, "confidence": d.confidence,
            "provenance": d.provenance}


@router.post("/{key}/drafts/competition-groups")
def generate_competition_group_draft(key: str, db: Session = Depends(get_db),
                                     _admin=Depends(require_admin)) -> dict:
    """P5-B1 — generate a competition-group draft from the indication's landscape sponsors (data-driven,
    no LLM). Lands as a draft; nothing is live until approved."""
    groups = suggest_competition_groups(db, key)
    draft_id = config_drafts.add_draft(db, key, "competition_groups", groups,
                                       confidence=1.0, provenance="sponsor_data")
    db.commit()
    return {"draft_id": str(draft_id), "kind": "competition_groups", "groups": groups}


@router.post("/{key}/drafts/ct-gov-query")
def generate_ct_gov_query_draft(key: str, db: Session = Depends(get_db),
                                _admin=Depends(require_admin)) -> dict:
    """P5-B4 — draft a CT.gov boolean-OR query from the indication's keyword vocabulary (deterministic)."""
    query = onboarding_generate.build_ct_gov_query(db, key)
    if not query:
        raise HTTPException(status_code=422, detail=f"no keyword vocabulary for {key!r} to build a query")
    draft_id = config_drafts.add_draft(db, key, "ct_gov_query", {"query": query},
                                       confidence=1.0, provenance="keyword_terms")
    db.commit()
    return {"draft_id": str(draft_id), "kind": "ct_gov_query", "query": query}


@router.post("/{key}/drafts/ai")
def generate_ai_drafts(key: str, mondo_term: str | None = Body(default=None, embed=True),
                       db: Session = Depends(get_db), _admin=Depends(require_admin)) -> dict:
    """P5-B2 — one LLM call → synonyms / keyword_rules / competitor drafts (all draft, never published).
    Returns empties + no drafts if the LLM profile is disabled."""
    drafted = onboarding_generate.draft_config(db, key, mondo_term=mondo_term)
    ids = onboarding_generate.persist_drafts(db, key, drafted)
    db.commit()
    return {"drafted": {k: len(v) for k, v in drafted.items()}, "draft_ids": ids}


@router.get("/{key}/drafts")
def list_indication_drafts(key: str, status: str | None = None,
                           db: Session = Depends(get_db), _admin=Depends(require_admin)) -> list[dict]:
    return [_draft_out(d) for d in config_drafts.list_drafts(db, key, status=status)]


@router.post("/{key}/drafts/{draft_id}/approve")
def approve_indication_draft(key: str, draft_id: str, db: Session = Depends(get_db),
                             _admin=Depends(require_admin)) -> dict:
    try:
        result = config_drafts.approve_draft(db, draft_id)
        db.commit()
    except config_drafts.UnsupportedKind as e:
        raise HTTPException(status_code=400, detail=str(e))
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    return result


@router.post("/{key}/drafts/{draft_id}/reject")
def reject_indication_draft(key: str, draft_id: str, db: Session = Depends(get_db),
                            _admin=Depends(require_admin)) -> dict:
    try:
        result = config_drafts.reject_draft(db, draft_id)
        db.commit()
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    return result

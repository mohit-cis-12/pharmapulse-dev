"""CI Scientists Live — event calendar CRUD + config (DOCS 05 §1, §6; 11).

Prefix ``/live``. Every endpoint requires the standard JWT Bearer; event
visibility is filtered by the caller's ``get_visible_indications`` (same rule as
feeds — 11 §8). Create/edit require ``live.manage``; SHIP (09) requires
``live.ship`` and lives in the ship router.

Session lifecycle, media proxy, processing and artifact endpoints land in
Phases 1-2; this file is the Phase-0 foundation (calendar + catalyst sync +
/live/config).
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import settings
from app.database import get_db
from app.dependencies import get_current_user, require_admin, require_permission, require_section
from app.entitlements import ALL, get_visible_indications
from app.live import ship as live_ship
from app.live.engines import (
    COST_RATES_USD_PER_HR,
    ENGINE_LABELS,
    ENGINE_MATRIX,
    TRANSCRIPTION_MODEL_OPTIONS,
)
from app.models.intelligence import Catalyst
from app.models.live_event import (
    LiveArtifact,
    LiveEvent,
    LiveSession,
    LiveSlide,
    LiveTranscriptSegment,
)
from app.models.therapy_area import TherapyArea
from app.schemas.live_event import (
    EVENT_TYPES,
    LiveEventCreate,
    LiveEventList,
    LiveEventOut,
    LiveEventUpdate,
)
from app.scope_gateway import scope_query

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/live", tags=["live"], dependencies=[Depends(require_section("liveevents"))])

# The timezone shortlist offered in the New-Event form (11 §2).
_TZ_SHORTLIST = [
    "Asia/Kolkata", "America/New_York", "Europe/London", "Europe/Paris", "US/Pacific",
]
_ACTIVE_SESSION_STATUSES = ("recording", "stalled", "transcribing")


# ── timezone helpers (11 §2) ────────────────────────────────────────────────
def _tz(name: str) -> ZoneInfo:
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError, KeyError):
        raise HTTPException(status_code=422, detail=f"Unknown timezone: {name}")


def _local_to_utc(local_str: str, tz_name: str) -> datetime:
    """Naive local ISO datetime + IANA tz → aware UTC datetime."""
    try:
        naive = datetime.fromisoformat(local_str)
    except ValueError:
        raise HTTPException(status_code=422, detail=f"Bad datetime: {local_str!r}")
    if naive.tzinfo is not None:          # already offset-aware — just normalize
        return naive.astimezone(timezone.utc)
    return naive.replace(tzinfo=_tz(tz_name)).astimezone(timezone.utc)


def _utc_to_local_iso(dt_utc: datetime, tz_name: str) -> str:
    if dt_utc.tzinfo is None:
        dt_utc = dt_utc.replace(tzinfo=timezone.utc)
    try:
        return dt_utc.astimezone(ZoneInfo(tz_name)).isoformat()
    except (ZoneInfoNotFoundError, ValueError, KeyError):
        return dt_utc.isoformat()


# ── feed-key entitlement (11 §8) ────────────────────────────────────────────
def _visible_enabled_areas(db: Session, visible) -> list[TherapyArea]:
    stmt = select(TherapyArea).where(TherapyArea.enabled.is_(True))
    stmt = scope_query(stmt, "TherapyArea", visible)   # tenant → key ∈ visible; ALL → unchanged
    stmt = stmt.order_by(TherapyArea.position.asc(), TherapyArea.key.asc())
    return list(db.execute(stmt).scalars())


def _validate_feed_keys(db: Session, feed_keys: list[str], visible) -> list[str]:
    """feed_keys ⊆ caller-visible enabled therapy_areas (05 §1). 4xx on a bad key
    rather than silently dropping it (attach_article_to_feeds would drop unknowns —
    18 §7 / 09 §2 hardening applies at ship, but we reject early here too)."""
    allowed = {t.key for t in _visible_enabled_areas(db, visible)}
    cleaned = [k.strip().upper() for k in feed_keys if k and k.strip()]
    if not cleaned:
        raise HTTPException(status_code=422, detail="At least one feed_key is required.")
    bad = [k for k in cleaned if k not in allowed]
    if bad:
        raise HTTPException(
            status_code=422,
            detail=f"Unknown or not-visible feed_keys: {bad}. Allowed: {sorted(allowed)}",
        )
    # de-dup, preserve order
    seen: set[str] = set()
    return [k for k in cleaned if not (k in seen or seen.add(k))]


# ── catalyst-calendar sync (04 §6, 11 §4) — best effort, never breaks CRUD ──
def _catalyst_type(event_type: str) -> str:
    return "earnings" if event_type == "earnings_call" else "conference"


def _sync_catalyst(db: Session, ev: LiveEvent, *, cancelled: bool = False) -> None:
    """Upsert the catalyst-calendar row for this event. Runs in its own try/commit
    so a calendar failure can NEVER fail event CRUD (11 §4)."""
    try:
        dedup = f"live_event:{ev.id}"
        row = db.execute(
            select(Catalyst).where(Catalyst.dedup_key == dedup)
        ).scalar_one_or_none()
        if row is None:
            row = Catalyst(dedup_key=dedup)
            db.add(row)
        row.event_date = ev.starts_at.date()
        row.date_precision = "day"
        row.catalyst_type = _catalyst_type(ev.event_type)
        row.title = ev.title
        row.company = ev.company
        row.indication = ev.feed_keys[0] if ev.feed_keys else None
        row.source = "live_events"
        row.confidence = 1.0
        row.status = "cancelled" if cancelled else "scheduled"
        db.flush()
        if ev.catalyst_id != row.id:
            ev.catalyst_id = row.id
        db.commit()
    except Exception as exc:  # noqa: BLE001 — calendar sync is best-effort
        db.rollback()
        logger.warning("catalyst sync failed for live_event %s: %s", ev.id, exc)


# ── serialization ───────────────────────────────────────────────────────────
def _active_session_ids(db: Session, event_ids: list) -> dict:
    if not event_ids:
        return {}
    rows = db.execute(
        select(LiveSession.event_id, LiveSession.id)
        .where(LiveSession.event_id.in_(event_ids),
               LiveSession.status.in_(_ACTIVE_SESSION_STATUSES))
        .order_by(LiveSession.started_at.desc())
    ).all()
    out: dict = {}
    for eid, sid in rows:
        out.setdefault(eid, sid)     # newest active session per event
    return out


def _out(ev: LiveEvent, active_session_id=None) -> LiveEventOut:
    return LiveEventOut(
        id=str(ev.id),
        title=ev.title,
        company=ev.company,
        ticker=ev.ticker,
        event_type=ev.event_type,
        feed_keys=list(ev.feed_keys or []),
        starts_at=ev.starts_at,
        starts_at_local=_utc_to_local_iso(ev.starts_at, ev.timezone),
        timezone=ev.timezone,
        duration_min=ev.duration_min,
        webcast_url=ev.webcast_url,
        notes=ev.notes,
        status=ev.status,
        embargo_at=ev.embargo_at,
        config=dict(ev.config or {}),
        article_id=str(ev.article_id) if ev.article_id else None,
        active_session_id=str(active_session_id) if active_session_id else None,
        catalyst_id=str(ev.catalyst_id) if ev.catalyst_id else None,
        created_by=str(ev.created_by) if ev.created_by else None,
        created_at=ev.created_at,
        updated_at=ev.updated_at,
    )


def _visible_or_404(db: Session, event_id: str, visible) -> LiveEvent:
    try:
        ev = db.get(LiveEvent, event_id)
    except Exception:
        ev = None
    if ev is None:
        raise HTTPException(status_code=404, detail="Event not found")
    if visible is not ALL and not (set(ev.feed_keys or []) & set(visible)):
        raise HTTPException(status_code=404, detail="Event not found")  # not an existence oracle
    return ev


# ── endpoints ───────────────────────────────────────────────────────────────
@router.get("/config")
def live_config(
    db: Session = Depends(get_db),
    _user=Depends(get_current_user),
    visible=Depends(get_visible_indications),
) -> dict:
    """Enums + visible feed keys + ASR engine/model options (sourced from the
    engine registry, not a hardcoded list — 17 §9) + defaults. Drives the
    New-Event and pre-flight forms."""
    areas = _visible_enabled_areas(db, visible)
    return {
        "event_types": sorted(EVENT_TYPES),
        "feed_keys": [{"key": t.key, "label": t.label} for t in areas],
        "timezones": _TZ_SHORTLIST,
        "asr": {
            "engines": ENGINE_MATRIX,
            "default_engine": settings.live_asr_engine,
            "models": TRANSCRIPTION_MODEL_OPTIONS,
            "labels": ENGINE_LABELS,
            "cost_rates": COST_RATES_USD_PER_HR,
        },
        "defaults": {
            "duration_min": 60,
            "timezone": "Asia/Kolkata",
            "keep_video": False,
            "slide_capture": True,
        },
        "disk": {"max_gb": settings.live_max_disk_gb},
    }


@router.get("/events", response_model=LiveEventList)
def list_events(
    from_: str | None = Query(None, alias="from"),
    to: str | None = Query(None, alias="to"),
    feed_key: str | None = None,
    status: str | None = None,
    limit: int = Query(200, ge=1, le=1000),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
    _user=Depends(get_current_user),
    visible=Depends(get_visible_indications),
) -> LiveEventList:
    """Calendar/list view. Date window applies to ``starts_at``; visibility
    filtered by feed_keys ∩ visible (11 §8)."""
    stmt = select(LiveEvent)
    if from_:
        stmt = stmt.where(LiveEvent.starts_at >= _local_to_utc(from_ + ("T00:00:00" if len(from_) == 10 else ""), "UTC"))
    if to:
        stmt = stmt.where(LiveEvent.starts_at < _local_to_utc(to + ("T00:00:00" if len(to) == 10 else ""), "UTC"))
    if status:
        stmt = stmt.where(LiveEvent.status == status.strip().lower())
    if feed_key:
        stmt = stmt.where(LiveEvent.feed_keys.any(feed_key.strip().upper()))
    if visible is not ALL:
        stmt = stmt.where(LiveEvent.feed_keys.overlap(list(visible)))
    stmt = stmt.order_by(LiveEvent.starts_at.desc())
    rows = list(db.execute(stmt.limit(limit).offset(offset)).scalars())
    active = _active_session_ids(db, [r.id for r in rows])
    return LiveEventList(
        items=[_out(r, active.get(r.id)) for r in rows],
        total=len(rows),
    )


@router.post("/events", response_model=LiveEventOut, status_code=201)
def create_event(
    payload: LiveEventCreate,
    db: Session = Depends(get_db),
    user=Depends(require_permission("live.manage")),
    visible=Depends(get_visible_indications),
) -> LiveEventOut:
    if payload.event_type not in EVENT_TYPES:
        raise HTTPException(status_code=422, detail=f"Unknown event_type: {payload.event_type}")
    feed_keys = _validate_feed_keys(db, payload.feed_keys, visible)
    starts_at = _local_to_utc(payload.starts_at_local, payload.timezone)
    _tz(payload.timezone)   # validate tz string
    ev = LiveEvent(
        title=payload.title.strip(),
        company=(payload.company or None),
        ticker=(payload.ticker or None),
        event_type=payload.event_type,
        feed_keys=feed_keys,
        starts_at=starts_at,
        timezone=payload.timezone,
        duration_min=payload.duration_min,
        webcast_url=(payload.webcast_url or None),
        notes=(payload.notes or None),
        embargo_at=payload.embargo_at,
        config=payload.config or {},
        created_by=user.id,
    )
    db.add(ev)
    db.commit()
    db.refresh(ev)
    _sync_catalyst(db, ev)       # best-effort; own transaction
    db.refresh(ev)
    return _out(ev)


@router.get("/events/{event_id}", response_model=dict)
def get_event(
    event_id: str,
    db: Session = Depends(get_db),
    _user=Depends(get_current_user),
    visible=Depends(get_visible_indications),
) -> dict:
    ev = _visible_or_404(db, event_id, visible)
    active = _active_session_ids(db, [ev.id]).get(ev.id)
    # latest session summary
    sess = db.execute(
        select(LiveSession).where(LiveSession.event_id == ev.id)
        .order_by(LiveSession.started_at.desc()).limit(1)
    ).scalar_one_or_none()
    # latest artifact meta
    art = db.execute(
        select(LiveArtifact).where(LiveArtifact.event_id == ev.id)
        .order_by(LiveArtifact.version.desc()).limit(1)
    ).scalar_one_or_none()
    return {
        "event": _out(ev, active).model_dump(),
        "latest_session": None if sess is None else {
            "id": str(sess.id), "status": sess.status,
            "started_at": sess.started_at.isoformat() if sess.started_at else None,
            "ended_at": sess.ended_at.isoformat() if sess.ended_at else None,
            "stats": dict(sess.stats or {}),
        },
        "latest_artifact": None if art is None else {
            "version": art.version, "status": art.status,
            "qa_count": len(art.qa_pairs or []),
            "metric_count": len(art.metrics or []),
            "updated_at": art.updated_at.isoformat() if art.updated_at else None,
        },
    }


@router.patch("/events/{event_id}", response_model=LiveEventOut)
def update_event(
    event_id: str,
    payload: LiveEventUpdate,
    db: Session = Depends(get_db),
    user=Depends(require_permission("live.manage")),
    visible=Depends(get_visible_indications),
) -> LiveEventOut:
    ev = _visible_or_404(db, event_id, visible)
    if ev.status == "shipped":
        # forbidden once shipped except notes (05 §1)
        provided = payload.model_dump(exclude_unset=True)
        if set(provided) - {"notes"}:
            raise HTTPException(status_code=409, detail="Shipped event: only notes can be edited.")

    data = payload.model_dump(exclude_unset=True)
    tz_changed = False
    if "event_type" in data:
        if data["event_type"] not in EVENT_TYPES:
            raise HTTPException(status_code=422, detail=f"Unknown event_type: {data['event_type']}")
        ev.event_type = data["event_type"]
    if "feed_keys" in data and data["feed_keys"] is not None:
        ev.feed_keys = _validate_feed_keys(db, data["feed_keys"], visible)
    for f in ("title", "company", "ticker", "webcast_url", "notes", "duration_min",
              "embargo_at", "config"):
        if f in data:
            setattr(ev, f, data[f])
    if "timezone" in data and data["timezone"]:
        _tz(data["timezone"])
        ev.timezone = data["timezone"]
        tz_changed = True
    if "starts_at_local" in data and data["starts_at_local"]:
        ev.starts_at = _local_to_utc(data["starts_at_local"], ev.timezone)
        tz_changed = True
    elif tz_changed:
        # tz changed but not the wall-clock — re-anchor UTC from the displayed local time
        ev.starts_at = _local_to_utc(_utc_to_local_iso(ev.starts_at, ev.timezone).split("+")[0].split("Z")[0], ev.timezone)
    db.commit()
    db.refresh(ev)
    _sync_catalyst(db, ev)
    db.refresh(ev)
    active = _active_session_ids(db, [ev.id]).get(ev.id)
    return _out(ev, active)


@router.post("/events/{event_id}/cancel", response_model=LiveEventOut)
def cancel_event(
    event_id: str,
    db: Session = Depends(get_db),
    user=Depends(require_permission("live.manage")),
    visible=Depends(get_visible_indications),
) -> LiveEventOut:
    ev = _visible_or_404(db, event_id, visible)
    if ev.status == "shipped":
        raise HTTPException(status_code=409, detail="Cannot cancel a shipped event.")
    ev.status = "cancelled"
    # Close any open capture session so its transcriber loop exits and its
    # admission slot is released — otherwise the local decode budget leaks
    # (review must-fix). No process_event: a cancelled event wants no artifact.
    from sqlalchemy import func as _func
    from sqlalchemy import select as _select

    from app.models.live_event import LiveSession as _LiveSession
    open_sessions = db.execute(
        _select(_LiveSession).where(_LiveSession.event_id == ev.id,
                                    _LiveSession.status.in_(("recording", "stalled")))
    ).scalars().all()
    for s in open_sessions:
        s.status = "closed"
        s.ended_at = _func.now()
    db.commit()
    db.refresh(ev)
    from app.api.live_sessions import release_admission
    for s in open_sessions:
        release_admission(str(s.id))
    _sync_catalyst(db, ev, cancelled=True)   # mark the catalyst cancelled/superseded
    db.refresh(ev)
    return _out(ev)


@router.delete("/events/{event_id}")
def delete_event(
    event_id: str,
    db: Session = Depends(get_db),
    _admin=Depends(require_admin),
) -> dict:
    """Admin-only, and only when never shipped. Cascades sessions/segments/slides/
    markers/artifacts via ON DELETE CASCADE (04 §2)."""
    ev = db.get(LiveEvent, event_id)
    if ev is None:
        raise HTTPException(status_code=404, detail="Event not found")
    if ev.status == "shipped" or ev.article_id is not None:
        raise HTTPException(status_code=409, detail="Cannot delete a shipped event.")
    db.delete(ev)
    db.commit()
    return {"ok": True}


# ── artifact read / review / regenerate / edit (05 §4) ───────────────────────
# These four endpoints are the human review-and-ship loop that Phase 1-2 left
# unbuilt: after process_event writes a DRAFT artifact and flips the event to
# `ready`, the reviewer needs to READ the full structured artifact, watch
# processing, regenerate, and EDIT before finalize+ship (all specced in 05 but
# previously only reachable via raw curl).
def _artifact_for(db: Session, event_id, version: int | None = None) -> LiveArtifact | None:
    stmt = select(LiveArtifact).where(LiveArtifact.event_id == event_id)
    if version is not None:
        return db.execute(stmt.where(LiveArtifact.version == version)).scalar_one_or_none()
    return db.execute(stmt.order_by(LiveArtifact.version.desc()).limit(1)).scalar_one_or_none()


def _event_session_ids(db: Session, event_id) -> list:
    return list(db.execute(
        select(LiveSession.id).where(LiveSession.event_id == event_id)
    ).scalars())


def _slide_out(s: LiveSlide) -> dict:
    # Slides are served ONLY through the authed /live/media proxy (05 §5); build
    # the same relative URLs the poll + sidecar use.
    return {
        "id": str(s.id), "idx": s.idx, "ts_ms": s.ts_ms, "phash": s.phash,
        "starred": s.starred, "hidden": s.hidden, "caption": s.caption,
        "width": s.width, "height": s.height,
        "url": f"/live/media/{s.image_key}",
        "thumb_url": f"/live/media/{s.thumb_key or s.image_key}",
    }


def _artifact_out(art: LiveArtifact) -> dict:
    return {
        "version": art.version, "status": art.status,
        "exec_summary": art.exec_summary,
        "sections": list(art.sections or []),
        "qa_pairs": list(art.qa_pairs or []),
        "metrics": list(art.metrics or []),
        "highlights": list(art.highlights or []),
        "speakers": list(art.speakers or []),
        "full_md": art.full_md,
        "llm_meta": dict(art.llm_meta or {}),
        "created_at": art.created_at.isoformat() if art.created_at else None,
        "updated_at": art.updated_at.isoformat() if art.updated_at else None,
    }


@router.get("/events/{event_id}/artifact")
def get_event_artifact(
    event_id: str,
    version: str | None = Query("latest"),
    db: Session = Depends(get_db),
    _user=Depends(get_current_user),
    visible=Depends(get_visible_indications),
) -> dict:
    """The full structured artifact + final transcript + slides for the Review UI.
    `version` = 'latest' (default) or an integer. Read-open to anyone who can see
    the event."""
    ev = _visible_or_404(db, event_id, visible)
    ver: int | None = None
    if version and version != "latest":
        try:
            ver = int(version)
        except ValueError:
            raise HTTPException(status_code=422, detail="version must be an integer or 'latest'")
    art = _artifact_for(db, ev.id, ver)
    if art is None:
        raise HTTPException(status_code=404, detail="No artifact for this event yet — process it first.")

    versions = db.execute(
        select(LiveArtifact.version, LiveArtifact.status, LiveArtifact.updated_at)
        .where(LiveArtifact.event_id == ev.id).order_by(LiveArtifact.version.desc())
    ).all()

    session_ids = _event_session_ids(db, ev.id)
    transcript: list[dict] = []
    slides: list[dict] = []
    if session_ids:
        seg_rows = db.execute(
            select(LiveTranscriptSegment).where(
                LiveTranscriptSegment.session_id.in_(session_ids),
                LiveTranscriptSegment.source == "final",
            ).order_by(LiveTranscriptSegment.t0_ms.asc(), LiveTranscriptSegment.idx.asc())
        ).scalars().all()
        transcript = [{
            "idx": s.idx, "t0_ms": s.t0_ms, "t1_ms": s.t1_ms, "text": s.text,
            "speaker": s.speaker, "section": s.section,
        } for s in seg_rows]
        slide_rows = db.execute(
            select(LiveSlide).where(LiveSlide.session_id.in_(session_ids))
            .order_by(LiveSlide.idx.asc())
        ).scalars().all()
        slides = [_slide_out(s) for s in slide_rows]

    return {
        "event": _out(ev, _active_session_ids(db, [ev.id]).get(ev.id)).model_dump(),
        "artifact": _artifact_out(art),
        "versions": [{"version": v, "status": st,
                      "updated_at": ua.isoformat() if ua else None} for v, st, ua in versions],
        "transcript": transcript,
        "slides": slides,
    }


# Canonical post-call pipeline steps for the Processing view (05 §4). Named to
# match process_event's stages; per-stage timing/model comes from llm_meta.
_PROCESSING_STEPS = ["finalize_audio", "transcribe", "structure", "exec_summary", "assemble"]


@router.get("/events/{event_id}/processing")
def get_event_processing(
    event_id: str,
    db: Session = Depends(get_db),
    _user=Depends(get_current_user),
    visible=Depends(get_visible_indications),
) -> dict:
    """`{state, steps[]}` for the Processing page. Coarse step status derives from
    event.status; per-stage detail (model/tokens/ms) comes from artifact.llm_meta
    (each structuring stage records its own entry)."""
    ev = _visible_or_404(db, event_id, visible)
    art = _artifact_for(db, ev.id, None)
    meta = dict(art.llm_meta or {}) if art else {}
    done = ev.status in ("ready", "shipped")

    steps: list[dict] = []
    for name in _PROCESSING_STEPS:
        info = meta.get(name) if isinstance(meta.get(name), dict) else None
        if info is not None:
            status = "done"
        elif done:
            status = "done"
        elif ev.status == "processing":
            status = "running"
        else:
            status = "pending"
        step = {"name": name, "status": status}
        if info:
            step.update({"model": info.get("model"), "ms": info.get("ms"),
                         "tokens": info.get("tokens")})
        steps.append(step)

    # Surface any extra stages present in llm_meta but not in the canonical list.
    for name, info in meta.items():
        if name not in _PROCESSING_STEPS and isinstance(info, dict):
            steps.append({"name": name, "status": "done", "model": info.get("model"),
                          "ms": info.get("ms"), "tokens": info.get("tokens")})

    return {
        "state": ev.status,
        "overall": "done" if done else ("running" if ev.status == "processing" else "pending"),
        "artifact_version": art.version if art else None,
        "artifact_status": art.status if art else None,
        "steps": steps,
    }


@router.post("/events/{event_id}/process", status_code=202)
def reprocess_event(
    event_id: str,
    step: str | None = Query(None),
    db: Session = Depends(get_db),
    _user=Depends(require_permission("live.manage")),
    visible=Depends(get_visible_indications),
) -> dict:
    """(Re)run the post-call pipeline. `step` re-runs a single structuring stage
    (drives the review Regenerate buttons); no `step` re-runs the whole pipeline.
    Enqueued on the live_final lane via the existing process_event task."""
    ev = _visible_or_404(db, event_id, visible)
    if ev.status == "shipped":
        raise HTTPException(status_code=409, detail="Unship before reprocessing a shipped event.")
    try:
        from workers.live_tasks import process_event
        process_event.delay(str(ev.id), step=step)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=503, detail=f"Could not enqueue processing: {exc}")
    # A full reprocess resets the event to processing; a single-stage regenerate
    # leaves the event `ready` (it only refreshes one artifact field).
    if step is None and ev.status not in ("processing",):
        ev.status = "processing"
        db.commit()
    return {"processing": True, "step": step}


class ArtifactPatch(BaseModel):
    exec_summary: str | None = None
    sections: list | None = None
    qa_pairs: list | None = None
    metrics: list | None = None
    highlights: list | None = None
    speakers: list | None = None
    full_md: str | None = None
    # [{id, starred?, hidden?, caption?}] — slide edits done alongside the artifact.
    slide_ops: list[dict] | None = None


def _clone_artifact_as_draft(db: Session, art: LiveArtifact) -> LiveArtifact:
    next_ver = (db.execute(
        select(func.coalesce(func.max(LiveArtifact.version), 0)).where(
            LiveArtifact.event_id == art.event_id)
    ).scalar_one()) + 1
    clone = LiveArtifact(
        event_id=art.event_id, version=next_ver, status="draft",
        exec_summary=art.exec_summary, sections=list(art.sections or []),
        qa_pairs=list(art.qa_pairs or []), metrics=list(art.metrics or []),
        highlights=list(art.highlights or []), speakers=list(art.speakers or []),
        full_md=art.full_md, llm_meta=dict(art.llm_meta or {}),
    )
    db.add(clone)
    db.flush()
    return clone


@router.patch("/events/{event_id}/artifact")
def patch_event_artifact(
    event_id: str,
    payload: ArtifactPatch,
    new_version: bool = Query(False),
    db: Session = Depends(get_db),
    _user=Depends(require_permission("live.manage")),
    visible=Depends(get_visible_indications),
) -> dict:
    """Human edits to the DRAFT artifact (05 §4). Editing a `final` artifact needs
    `?new_version=true`, which branches a fresh draft (finalized versions are
    immutable — the shipped article references a specific version)."""
    ev = _visible_or_404(db, event_id, visible)
    art = _artifact_for(db, ev.id, None)
    if art is None:
        raise HTTPException(status_code=409, detail="No artifact to edit — process the event first.")
    if art.status == "final":
        if not new_version:
            raise HTTPException(
                status_code=409,
                detail="Artifact is final; pass ?new_version=true to branch a new draft.")
        art = _clone_artifact_as_draft(db, art)

    data = payload.model_dump(exclude_unset=True)
    # JSONB columns must be REASSIGNED (not mutated in place) for SQLAlchemy to
    # detect the change; model_dump gives fresh values so setattr is safe.
    for f in ("exec_summary", "sections", "qa_pairs", "metrics", "highlights",
              "speakers", "full_md"):
        if f in data and data[f] is not None:
            setattr(art, f, data[f])

    slide_ops = data.get("slide_ops")
    if slide_ops:
        allowed = set(_event_session_ids(db, ev.id))
        for op in slide_ops:
            sid = op.get("id")
            if not sid:
                continue
            slide = db.get(LiveSlide, sid)
            if slide is None or slide.session_id not in allowed:
                continue
            if "starred" in op:
                slide.starred = bool(op["starred"])
            if "hidden" in op:
                slide.hidden = bool(op["hidden"])
            if "caption" in op:
                slide.caption = op["caption"]

    db.commit()
    db.refresh(art)
    return {"version": art.version, "status": art.status, "updated": True}


# ── artifact finalize + SHIP (09) ────────────────────────────────────────────
class ShipRequest(BaseModel):
    feed_keys: list[str] = Field(..., min_length=1)
    headline: str = Field(..., min_length=1)
    event_type: str | None = None
    materiality_override: int | None = None
    artifact_version: int | None = None


@router.post("/events/{event_id}/artifact/finalize")
def finalize_event_artifact(
    event_id: str,
    db: Session = Depends(get_db),
    _user=Depends(require_permission("live.manage")),
    visible=Depends(get_visible_indications),
) -> dict:
    ev = _visible_or_404(db, event_id, visible)
    return live_ship.finalize_artifact(db, ev)


@router.post("/events/{event_id}/ship", status_code=201)
def ship_live_event(
    event_id: str,
    payload: ShipRequest,
    db: Session = Depends(get_db),
    user=Depends(require_permission("live.ship")),
    visible=Depends(get_visible_indications),
) -> dict:
    ev = _visible_or_404(db, event_id, visible)
    feed_keys = _validate_feed_keys(db, payload.feed_keys, visible)
    return live_ship.ship_event(
        db, ev, feed_keys=feed_keys, headline=payload.headline.strip(),
        event_type=payload.event_type, materiality_override=payload.materiality_override,
        artifact_version=payload.artifact_version, user=user)


@router.post("/events/{event_id}/reship", status_code=201)
def reship_live_event(
    event_id: str,
    payload: ShipRequest,
    db: Session = Depends(get_db),
    user=Depends(require_permission("live.ship")),
    visible=Depends(get_visible_indications),
) -> dict:
    """Re-publish after a new final artifact version — updates the SAME article in
    place (URL identity ⇒ no duplicate). ``ship_event`` detects the existing article."""
    ev = _visible_or_404(db, event_id, visible)
    feed_keys = _validate_feed_keys(db, payload.feed_keys, visible)
    return live_ship.ship_event(
        db, ev, feed_keys=feed_keys, headline=payload.headline.strip(),
        event_type=payload.event_type, materiality_override=payload.materiality_override,
        artifact_version=payload.artifact_version, user=user)


@router.post("/events/{event_id}/unship")
def unship_live_event(
    event_id: str,
    db: Session = Depends(get_db),
    _admin=Depends(require_admin),
) -> dict:
    ev = db.get(LiveEvent, event_id)
    if ev is None:
        raise HTTPException(status_code=404, detail="Event not found")
    return live_ship.unship_event(db, ev)

"""CI Scientists Live — session lifecycle + media proxy (DOCS 05 §2, §5; 06).

Go Live, chunk upload (idempotent), slide capture (server near-dup guard),
markers, the 2.5 s segment poll, and session end. Plus the authed media proxy
that streams slides from MinIO (which is never exposed via the tunnel — 05 §5).

Capture is low-risk, so Go-Live / Studio actions are open to any user who can SEE
the event (feed_keys ∩ visible ≠ ∅); create/edit stay on live.manage (11 §8).
"""
from __future__ import annotations

import logging

from fastapi import (
    APIRouter, Depends, File, Form, Header, HTTPException, Request, Response, UploadFile,
)
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import settings
from app.database import get_db
from app.dependencies import get_current_user, require_permission, require_section
from app.entitlements import ALL, get_visible_indications
from app.live import media
from app.live.engines import ENGINE_DEFAULT_MODEL
from app.models.live_event import (
    LiveAudioChunk, LiveEvent, LiveMarker, LiveSession, LiveSlide, LiveTranscriptSegment,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/live", tags=["live"], dependencies=[Depends(require_section("liveevents"))])

_OPEN_SESSION_STATUSES = ("recording", "stalled")
_MAX_CHUNK_BYTES = 1_000_000       # 1 MB (05 §2)
_MAX_SLIDE_BYTES = 2_000_000       # 2 MB (05 §2)
_SEQ_GAP_LIMIT = 50                # absurd jump ⇒ client desync ⇒ 422 (05 §2)
_NEAR_DUP_THRESHOLD = 4            # hamming ≤ 4 vs last 5 ⇒ near-dup (06 §3)


# ── access helpers ──────────────────────────────────────────────────────────
def _event_visible(ev: LiveEvent | None, visible) -> bool:
    if ev is None:
        return False
    return visible is ALL or bool(set(ev.feed_keys or []) & set(visible))


def _load_session(db: Session, sid: str, visible) -> tuple[LiveSession, LiveEvent]:
    try:
        sess = db.get(LiveSession, sid)
    except Exception:
        sess = None
    if sess is None:
        raise HTTPException(status_code=404, detail="Session not found")
    ev = db.get(LiveEvent, sess.event_id)
    if not _event_visible(ev, visible):
        raise HTTPException(status_code=404, detail="Session not found")
    return sess, ev


def _redis():
    try:
        import redis

        return redis.from_url(settings.redis_url, socket_timeout=2, socket_connect_timeout=2)
    except Exception:  # noqa: BLE001
        return None


def release_admission(sid: str) -> None:
    """Idempotently drop a session from the admission SETs (paired with _admit).
    Called on end/cancel and by the hourly sweep so a slot is never leaked."""
    r = _redis()
    if r is None:
        return
    try:
        r.srem("live:active_sessions", sid)
        r.srem("live:local_active_sessions", sid)
        r.delete(f"live:{sid}:local", f"live:{sid}:mode")
    except Exception:  # noqa: BLE001
        pass


def _resolve_interim(ev: LiveEvent) -> dict:
    """Resolve the interim-pane engine for this event (cloud offload vs local).
    A session is 'local' (consumes a bounded local decode slot) when it resolves
    to faster_whisper OR incremental cloud offload is disabled."""
    from app.live import transcription

    resolved = transcription.resolve_transcription_engine(
        "live", event_type=ev.event_type, embargo_at=ev.embargo_at, event_config=dict(ev.config or {}))
    is_local = (resolved["engine"] == "faster_whisper") or (not settings.live_incremental_transcription)
    return {"engine": resolved["engine"], "is_local": is_local}


def _admit(r, sid: str, is_local: bool) -> str:
    """Idempotent admission (Redis session sets — self-correcting on resume). LOCAL
    sessions are capped at ``live_max_local_sessions`` (the box's decode budget);
    cloud-routed sessions scale to the ``live_max_sessions`` soft cap. Over a cap →
    'deferred' (capture still accepted, interim throttled; the FINAL is unaffected)."""
    if r is None:
        return "live"
    try:
        r.sadd("live:active_sessions", sid)
        overall = r.scard("live:active_sessions")
        local = 0
        if is_local:
            r.sadd("live:local_active_sessions", sid)
            r.set(f"live:{sid}:local", "1")
            local = r.scard("live:local_active_sessions")
        deferred = (is_local and local > settings.live_max_local_sessions) or (overall > settings.live_max_sessions)
        mode = "deferred" if deferred else "live"
        r.set(f"live:{sid}:mode", mode, ex=8 * 3600)
        return mode
    except Exception:  # noqa: BLE001 — a degraded Redis must FAIL SAFE to 'deferred'
        return "deferred"      # throttle rather than over-admit past the box's budget


def _resolved_live_asr(engine: str = "faster_whisper", mode: str = "live") -> dict:
    """The live-pane engine + admission mode surfaced to the Studio."""
    model = (settings.live_interim_asr_model if engine == "faster_whisper"
             else settings.live_interim_cloud_engine)
    return {"engine": engine, "model": model, "mode": mode, "warm": False}


# ── Go Live ─────────────────────────────────────────────────────────────────
@router.post("/events/{event_id}/sessions", status_code=201, dependencies=[Depends(require_permission("live.manage"))])
def go_live(
    event_id: str,
    request: Request,
    db: Session = Depends(get_db),
    user=Depends(get_current_user),
    visible=Depends(get_visible_indications),
) -> dict:
    ev = db.get(LiveEvent, event_id)
    if not _event_visible(ev, visible):
        raise HTTPException(status_code=404, detail="Event not found")
    if ev.status in ("shipped", "cancelled", "archived"):
        raise HTTPException(status_code=409, detail=f"Event is {ev.status}; cannot capture.")

    # Reuse an open session (resume) if one exists, else create.
    sess = db.execute(
        select(LiveSession).where(
            LiveSession.event_id == ev.id,
            LiveSession.status.in_(_OPEN_SESSION_STATUSES),
        ).order_by(LiveSession.started_at.desc()).limit(1)
    ).scalar_one_or_none()
    resume = sess is not None
    if sess is None:
        sess = LiveSession(
            event_id=ev.id, status="recording", last_seq=-1,
            capture_kind=None, user_agent=request.headers.get("user-agent"),
            created_by=user.id,
        )
        db.add(sess)
    if ev.status == "scheduled":
        ev.status = "live"
    db.commit()
    db.refresh(sess)

    # Admission control (idempotent on resume): cap LOCAL sessions to the box's
    # decode budget; cloud-routed sessions scale out. Over-cap → 'deferred' (still
    # captures + still gets a full FINAL; only the interim pane is throttled).
    interim = _resolve_interim(ev)
    mode = _admit(_redis(), str(sess.id), interim["is_local"])

    # Enqueue the live-pane transcriber (idempotent — one loop per session).
    try:
        from workers.live_tasks import session_transcriber
        session_transcriber.delay(str(sess.id))
    except Exception as exc:  # noqa: BLE001 — broker down must not block Go-Live
        logger.warning("could not enqueue session_transcriber(%s): %s", sess.id, exc)

    return {
        "session_id": str(sess.id), "event_id": str(ev.id), "resume": resume,
        "next_seq": sess.last_seq + 1, "poll_after": None,
        "asr": _resolved_live_asr(interim["engine"], mode),
    }


# ── chunk upload (idempotent) ───────────────────────────────────────────────
@router.post("/sessions/{sid}/chunks", dependencies=[Depends(require_permission("live.manage"))])
async def upload_chunk(
    sid: str,
    request: Request,
    x_seq: int = Header(..., alias="X-Seq"),
    x_client_ts: int | None = Header(None, alias="X-Client-Ts"),
    db: Session = Depends(get_db),
    _user=Depends(get_current_user),
    visible=Depends(get_visible_indications),
) -> dict:
    sess, ev = _load_session(db, sid, visible)
    if sess.status not in _OPEN_SESSION_STATUSES:
        raise HTTPException(status_code=409, detail="session_closed")
    body = await request.body()
    if len(body) > _MAX_CHUNK_BYTES:
        raise HTTPException(status_code=413, detail="too_large")
    if x_seq < 0 or x_seq > sess.last_seq + _SEQ_GAP_LIMIT:
        raise HTTPException(status_code=422, detail="seq_gap_too_large")

    existing = db.get(LiveAudioChunk, {"session_id": sess.id, "seq": x_seq})
    if existing is not None:
        return {"accepted": True, "dup": True, "next_seq": sess.last_seq + 1}

    media.write_chunk(str(ev.id), str(sess.id), x_seq, body)
    db.add(LiveAudioChunk(
        session_id=sess.id, seq=x_seq, byte_len=len(body), client_ts_ms=x_client_ts,
    ))
    if x_seq > sess.last_seq:
        sess.last_seq = x_seq
    db.commit()
    return {"accepted": True, "next_seq": sess.last_seq + 1}


# ── slide capture (server near-dup guard) ───────────────────────────────────
@router.post("/sessions/{sid}/slides", status_code=201, dependencies=[Depends(require_permission("live.manage"))])
async def upload_slide(
    sid: str,
    image: UploadFile = File(...),
    ts_ms: int = Form(...),
    phash: str = Form(...),
    trigger: str = Form("auto"),
    width: int | None = Form(None),
    height: int | None = Form(None),
    db: Session = Depends(get_db),
    _user=Depends(get_current_user),
    visible=Depends(get_visible_indications),
):
    sess, ev = _load_session(db, sid, visible)
    if sess.status not in _OPEN_SESSION_STATUSES:
        raise HTTPException(status_code=409, detail="session_closed")
    data = await image.read()
    if len(data) > _MAX_SLIDE_BYTES:
        raise HTTPException(status_code=413, detail="too_large")

    # Server-authoritative near-dup test (auto captures only; manual bypasses).
    if trigger != "manual":
        recent = db.execute(
            select(LiveSlide.phash).where(LiveSlide.session_id == sess.id)
            .order_by(LiveSlide.idx.desc()).limit(5)
        ).scalars().all()
        if media.is_near_duplicate(phash, list(recent), _NEAR_DUP_THRESHOLD):
            return {"stored": False, "reason": "near_duplicate"}

    next_idx = (db.execute(
        select(func.coalesce(func.max(LiveSlide.idx), -1)).where(LiveSlide.session_id == sess.id)
    ).scalar_one()) + 1
    key = media.slide_key(str(ev.id), str(sess.id), next_idx)
    media.put_object(key, data, "image/jpeg")
    slide = LiveSlide(
        session_id=sess.id, idx=next_idx, ts_ms=ts_ms, phash=phash, image_key=key,
        width=width, height=height, byte_len=len(data),
        trigger="manual" if trigger == "manual" else "auto",
    )
    db.add(slide)
    db.commit()
    db.refresh(slide)
    return {"stored": True, "slide": {
        "id": str(slide.id), "idx": slide.idx, "ts_ms": slide.ts_ms,
        "url": f"/live/media/{key}",
    }}


# ── markers ─────────────────────────────────────────────────────────────────
@router.post("/sessions/{sid}/markers", status_code=201, dependencies=[Depends(require_permission("live.manage"))])
def add_marker(
    sid: str,
    payload: dict,
    db: Session = Depends(get_db),
    user=Depends(get_current_user),
    visible=Depends(get_visible_indications),
) -> dict:
    sess, _ev = _load_session(db, sid, visible)
    kind = str(payload.get("kind", "")).strip()
    if kind not in ("qa_start", "star", "note"):
        raise HTTPException(status_code=422, detail="kind must be qa_start | star | note")
    ts_ms = int(payload.get("ts_ms", 0))
    # qa_start is singular per session — a second call MOVES it.
    if kind == "qa_start":
        existing = db.execute(
            select(LiveMarker).where(LiveMarker.session_id == sess.id, LiveMarker.kind == "qa_start")
        ).scalar_one_or_none()
        if existing is not None:
            existing.ts_ms = ts_ms
            db.commit()
            return {"id": str(existing.id), "kind": "qa_start", "ts_ms": ts_ms, "moved": True}
    marker = LiveMarker(session_id=sess.id, ts_ms=ts_ms, kind=kind,
                        body=payload.get("body"), created_by=user.id)
    db.add(marker)
    db.commit()
    db.refresh(marker)
    return {"id": str(marker.id), "kind": marker.kind, "ts_ms": marker.ts_ms}


# ── the 2.5 s poll ──────────────────────────────────────────────────────────
@router.get("/sessions/{sid}/segments")
def poll_segments(
    sid: str,
    after: str | None = None,           # opaque cursor "source:idx"
    include: str = "",
    slide_after: int = -1,
    db: Session = Depends(get_db),
    _user=Depends(get_current_user),
    visible=Depends(get_visible_indications),
) -> dict:
    sess, _ev = _load_session(db, sid, visible)
    source, after_idx = "live", -1
    if after and ":" in after:
        source, _, raw = after.partition(":")
        try:
            after_idx = int(raw)
        except ValueError:
            after_idx = -1

    seg_rows = db.execute(
        select(LiveTranscriptSegment).where(
            LiveTranscriptSegment.session_id == sess.id,
            LiveTranscriptSegment.source == source,
            LiveTranscriptSegment.idx > after_idx,
        ).order_by(LiveTranscriptSegment.idx.asc()).limit(500)
    ).scalars().all()
    segments = [{
        "idx": s.idx, "t0_ms": s.t0_ms, "t1_ms": s.t1_ms, "text": s.text,
        "is_final": s.is_final, "source": s.source, "speaker": s.speaker,
    } for s in seg_rows]
    cursor = f"{source}:{seg_rows[-1].idx}" if seg_rows else (after or f"{source}:{after_idx}")

    out: dict = {"cursor": cursor, "segments": segments}

    if "slides" in include:
        slide_rows = db.execute(
            select(LiveSlide).where(
                LiveSlide.session_id == sess.id, LiveSlide.idx > slide_after,
                LiveSlide.hidden.is_(False),
            ).order_by(LiveSlide.idx.asc())
        ).scalars().all()
        out["slides_new"] = [{
            "id": str(s.id), "idx": s.idx, "ts_ms": s.ts_ms, "starred": s.starred,
            "thumb_url": f"/live/media/{s.image_key}",
        } for s in slide_rows]

    if "health" in include:
        transcribed_seq = db.execute(
            select(func.coalesce(func.max(LiveAudioChunk.seq), -1)).where(
                LiveAudioChunk.session_id == sess.id, LiveAudioChunk.transcribed.is_(True))
        ).scalar_one()
        # Lag from the real capture clock (client_ts_ms), not seq*5000 — under
        # client-side VAD chunks are not 5 s of wall-clock apart (04 §5). Any
        # failure falls back to the seq estimate: this is the HOT poll path, a
        # cosmetic metric must never 500 the live pane.
        lag_ms = max(0, (sess.last_seq - transcribed_seq)) * 5000
        try:
            def _ts(seq: int):
                if seq < 0:
                    return None
                return db.execute(
                    select(LiveAudioChunk.client_ts_ms).where(
                        LiveAudioChunk.session_id == sess.id, LiveAudioChunk.seq == seq)
                ).scalar_one_or_none()
            last_ts, done_ts = _ts(sess.last_seq), _ts(transcribed_seq)
            if last_ts is not None and done_ts is not None:
                lag_ms = max(0, int(last_ts) - int(done_ts))
        except Exception:  # noqa: BLE001 — never break the poll for a health figure
            pass
        # Real free-space check on the live_media volume (was hardcoded True). Cheap
        # (one statvfs), and never 500s the hot poll: any failure falls back to True.
        try:
            import shutil
            disk_ok = shutil.disk_usage(settings.live_media_dir).free > 2 * 1024 ** 3  # >2 GB headroom
        except Exception:  # noqa: BLE001
            disk_ok = True
        # Progress/diagnostics written by the in-call loop (workers.live_tasks._set_interim).
        # Without this the pane cannot tell "waiting for the first window" from "the loop
        # died 30 minutes ago" — both render as an empty transcript.
        interim = dict((sess.stats or {}).get("interim") or {})
        # Report the ENGINE ACTUALLY IN USE. This used to be hardcoded to
        # live_interim_asr_model ("base.en") even in Gemini-only mode, so the health
        # payload named a model that never ran.
        asr_model = interim.get("engine") or (
            f"gemini/{ENGINE_DEFAULT_MODEL['gemini']}" if settings.live_gemini_only
            else settings.live_interim_asr_model
        )
        out["health"] = {
            "session_status": sess.status,
            "last_seq": sess.last_seq,
            "transcribed_seq": transcribed_seq,
            "lag_ms": lag_ms,
            "asr_model": asr_model,
            "disk_ok": disk_ok,
            # Windowed-transcription progress. window_s is the analyst's worst-case wait
            # for the first block, so the UI can show an honest countdown instead of an
            # indefinite "Waiting for the first words…".
            "interim_state": interim.get("state") or "starting",
            "captured_s": interim.get("captured_s"),
            "windows_done": interim.get("windows_done"),
            "windows_pending": interim.get("windows_pending"),
            "next_window_in_s": interim.get("next_window_in_s"),
            "window_s": interim.get("window_s") or settings.live_gemini_window_s,
            "interim_error": interim.get("last_error"),
        }
    return out


# ── end ─────────────────────────────────────────────────────────────────────
@router.post("/sessions/{sid}/end", status_code=202, dependencies=[Depends(require_permission("live.manage"))])
def end_session(
    sid: str,
    payload: dict | None = None,
    db: Session = Depends(get_db),
    _user=Depends(get_current_user),
    visible=Depends(get_visible_indications),
) -> dict:
    sess, ev = _load_session(db, sid, visible)
    if sess.status in ("closed", "done"):
        return {"processing": True, "already_closed": True}
    sess.status = "closed"
    sess.ended_at = func.now()
    if payload and isinstance(payload.get("client_stats"), dict):
        stats = dict(sess.stats or {})
        stats["client_stats"] = payload["client_stats"]
        sess.stats = stats
    if ev.status in ("scheduled", "live"):
        ev.status = "processing"
    db.commit()

    # Release the admission slot the moment live capture ends — the interim decode
    # loop stops here; the post-call final runs on a separate lane/budget. Idempotent
    # with process_event's finally-release (review must-fix: don't depend on the task).
    release_admission(str(sess.id))

    try:
        from workers.live_tasks import process_event
        process_event.delay(str(ev.id))
    except Exception as exc:  # noqa: BLE001
        logger.warning("could not enqueue process_event(%s): %s", ev.id, exc)
    return {"processing": True}


# ── media proxy (authed; MinIO never exposed directly) ──────────────────────
@router.get("/media/{key:path}")
def media_proxy(
    key: str,
    db: Session = Depends(get_db),
    _user=Depends(get_current_user),
    visible=Depends(get_visible_indications),
):
    event_id = media.event_id_from_key(key)
    if event_id is None:
        raise HTTPException(status_code=404, detail="Not found")
    ev = db.get(LiveEvent, event_id)
    if not _event_visible(ev, visible):
        raise HTTPException(status_code=404, detail="Not found")
    try:
        data, content_type = media.get_object(key)
    except Exception:
        raise HTTPException(status_code=404, detail="Not found")
    return Response(
        content=data, media_type=content_type,
        headers={"Cache-Control": "private, max-age=31536000, immutable",
                 "ETag": f'"{abs(hash(key)) & 0xffffffff:x}"'},
    )

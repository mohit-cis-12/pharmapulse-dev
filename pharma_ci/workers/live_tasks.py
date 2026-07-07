"""CI Scientists Live — Celery tasks (queues ``live_interim`` + ``live_final``).

* ``session_transcriber`` — the live-pane ASR loop during capture. Runs on the
  THREADS-pool ``live_worker_interim`` service so ALL concurrent sessions share
  ONE resident faster-whisper model (see app/live/asr.py). Engine is resolved
  per-session: NON-embargoed calls can offload the pane to fast cloud STT (Groq
  turbo) so concurrency scales past the box's ~4-5 local-decode ceiling;
  embargoed/medical_congress/offline stay LOCAL (no egress) and are bounded by
  the decode gate + admission control.
* ``process_event``       — post-call finalize → transcribe → structure → ship-
  ready. Runs on the ``live_worker_final`` (prefork=1) lane so a long local final
  never blocks a live pane. Non-embargoed final = Gemini whole-file (~0 local CPU).
* ``live_calendar_sweep`` — hourly hygiene: re-dispatch orphaned recording
  sessions (whose loop-lock has expired), flag chunk-starved sessions ``stalled``,
  and reconcile leaked admission entries.

Audio transcription lives in ``app/live/transcription.py`` / ``asr.py``, NEVER
``app/llm.py`` (18 §8).
"""
from __future__ import annotations

import logging

from app.config import settings
from workers.celery_app import celery_app

logger = logging.getLogger(__name__)

_OPEN_STATUSES = ("recording", "stalled")
_POLL_S = 6.0                       # live-pane refresh cadence (10-12 s lag budget, 07 §2)
_POLL_DEFERRED_S = 12.0             # throttled cadence for admission-deferred sessions
# Loop-lock TTL. Long enough to cover a whole-decode cycle (which grows with call
# length until incremental is enabled) so the lock does not lapse mid-decode and
# spawn a 2nd loop; short enough that a genuinely dead loop is resurrected by the
# sweep within a few minutes. The segment writes are ALSO idempotent (ON CONFLICT)
# so a transient double-loop can never corrupt data — belt and suspenders.
_LOCK_TTL_MS = 300_000
# Refresh/release only if WE still own the lock (token match) — never stomp a lock
# a resurrected loop legitimately took over.
_LUA_REFRESH = ("if redis.call('get', KEYS[1]) == ARGV[1] then "
                "return redis.call('pexpire', KEYS[1], ARGV[2]) else return 0 end")
_LUA_RELEASE = ("if redis.call('get', KEYS[1]) == ARGV[1] then "
                "return redis.call('del', KEYS[1]) else return 0 end")


def _domain_prompt(company: str | None, ticker: str | None) -> str:
    """Whisper initial_prompt seed to bias pharma/company vocabulary (07 §5)."""
    bits = [b for b in (company, f"({ticker})" if ticker else None) if b]
    head = " ".join(bits).strip()
    return (f"{head} earnings call." if head else "Pharmaceutical earnings call.")


def _redis():
    try:
        import redis

        return redis.from_url(settings.redis_url, socket_timeout=2, socket_connect_timeout=2)
    except Exception as exc:  # noqa: BLE001 — no redis ⇒ run unlocked (single worker)
        logger.debug("live: no redis (%s)", exc)
        return None


def _release_admission(r, session_id: str) -> None:
    """Idempotently drop a session from the admission SETs (paired with _admit)."""
    if r is None or not session_id:
        return
    try:
        r.srem("live:active_sessions", session_id)
        r.srem("live:local_active_sessions", session_id)
        r.delete(f"live:{session_id}:local", f"live:{session_id}:mode")
    except Exception:  # noqa: BLE001
        pass


def _interim_local_kwargs() -> dict:
    """Shared-model decode kwargs for the LOCAL interim pane: the interim model
    (base.en, few threads, many workers), greedy, no cross-window conditioning."""
    return {
        "model": settings.live_interim_asr_model,
        "cpu_threads": settings.live_interim_cpu_threads,
        "num_workers": settings.live_max_concurrent_decodes,
        "beam_size": settings.live_interim_beam_size,
        "condition_on_previous_text": False,
    }


@celery_app.task(bind=True, name="workers.live_tasks.session_transcriber")
def session_transcriber(self, session_id: str) -> dict:
    """Live-pane transcription loop for one capture session (DOCS 07 §2, Q-LIVE=A).

    Engine is resolved per-session (cloud offload for non-embargoed, local for
    embargoed/offline). Each pass transcribes the call audio and UPSERTs
    ``source='live'`` interim segments (idx 0..N; revisable IN PLACE via an atomic
    INSERT … ON CONFLICT, so a transient double-loop can never corrupt rows). A
    token'd Redis lock — refreshed each cycle AND before the long decode, released
    only if we still own it — keeps one loop per session and frees fast if the loop
    dies. Restart-safe: cursor derived from the DB, writes idempotent."""
    import os
    import tempfile
    import uuid

    from sqlalchemy import update
    from sqlalchemy.dialects.postgresql import insert as pg_insert

    from app.database import SessionLocal
    from app.live import asr, media, transcription
    from app.models.live_event import (
        LiveAudioChunk, LiveEvent, LiveSession, LiveTranscriptSegment,
    )

    r = _redis()
    lock_key = f"live:{session_id}:loop"
    token = uuid.uuid4().hex
    if r is not None:
        try:
            if not r.set(lock_key, token, nx=True, px=_LOCK_TTL_MS):
                logger.info("session_transcriber(%s): a loop already holds the lock", session_id)
                return {"session_id": session_id, "status": "already_running"}
        except Exception as exc:  # noqa: BLE001
            logger.debug("session_transcriber(%s): lock set failed (%s)", session_id, exc)
            r = None

    def _heartbeat() -> bool:
        """Refresh the lock iff we still own it. False ⇒ lock lost ⇒ stop the loop."""
        if r is None:
            return True
        try:
            return bool(r.eval(_LUA_REFRESH, 1, lock_key, token, _LOCK_TTL_MS))
        except Exception:  # noqa: BLE001
            return True   # a redis hiccup must not kill a healthy loop; idempotent writes cover us

    try:
        with SessionLocal() as db:
            sess = db.get(LiveSession, session_id)
            if sess is None:
                return {"session_id": session_id, "status": "no_session"}
            ev = db.get(LiveEvent, sess.event_id)
            event_id, company, ticker = str(ev.id), ev.company, ev.ticker
            event_type, embargo_at, cfg_json = ev.event_type, ev.embargo_at, dict(ev.config or {})

        prompt = _domain_prompt(company, ticker)
        resolved = transcription.resolve_transcription_engine(
            "live", event_type=event_type, embargo_at=embargo_at, event_config=cfg_json)
        use_cloud = (resolved["engine"] != "faster_whisper") and settings.live_incremental_transcription
        emitted = 0

        while True:
            if not _heartbeat():
                logger.info("session_transcriber(%s): lock lost, yielding", session_id)
                break

            with SessionLocal() as db:
                sess = db.get(LiveSession, session_id)
                if sess is None:
                    break
                last_seq, status = sess.last_seq, sess.status
            mode, reserved = None, 0
            if r is not None:
                try:
                    m = r.get(f"live:{session_id}:mode")
                    mode = m.decode() if isinstance(m, bytes) else m
                    reserved = int(r.get("live:decode_reserved") or 0)
                except Exception:  # noqa: BLE001
                    pass

            cdir = media.chunk_dir(event_id, session_id)
            present = [i for i in range(0, last_seq + 1) if (cdir / f"{i}.webm").exists()]

            if present:
                segs = None
                if settings.live_incremental_transcription:
                    segs = _incremental_pass(
                        db_factory=SessionLocal, cdir=cdir, session_id=session_id,
                        present=present, prompt=prompt, use_cloud=use_cloud,
                        resolved=resolved, event_type=event_type, embargo_at=embargo_at,
                        cfg_json=cfg_json)
                if segs is None:
                    _heartbeat()   # cover the long decode with a fresh TTL
                    tmp = tempfile.NamedTemporaryFile(suffix=".webm", delete=False)
                    try:
                        for i in present:
                            tmp.write((cdir / f"{i}.webm").read_bytes())
                        tmp.flush()
                        tmp.close()
                        segs = asr.transcribe_file(tmp.name, initial_prompt=prompt, **_interim_local_kwargs())
                    except Exception as exc:  # noqa: BLE001 — a bad decode must not kill the loop
                        logger.warning("session_transcriber(%s) decode failed: %s", session_id, exc)
                        segs = None
                    finally:
                        try:
                            os.unlink(tmp.name)
                        except OSError:
                            pass

                if segs is not None:
                    with SessionLocal() as db:
                        for idx, s in enumerate(segs):
                            # Atomic idempotent upsert — a transient 2nd loop can
                            # replay the same idx without an IntegrityError/rollback.
                            db.execute(
                                pg_insert(LiveTranscriptSegment.__table__).values(
                                    session_id=session_id, source="live", idx=idx,
                                    t0_ms=s["t0_ms"], t1_ms=s["t1_ms"], text=s["text"], is_final=False,
                                ).on_conflict_do_update(
                                    index_elements=["session_id", "source", "idx"],
                                    set_={"t0_ms": s["t0_ms"], "t1_ms": s["t1_ms"], "text": s["text"]},
                                )
                            )
                        db.execute(
                            update(LiveAudioChunk)
                            .where(LiveAudioChunk.session_id == session_id,
                                   LiveAudioChunk.seq.in_(present))
                            .values(transcribed=True)
                        )
                        db.commit()
                    emitted = len(segs)

            if status not in _OPEN_STATUSES:
                break
            import time
            base = _POLL_DEFERRED_S if mode == "deferred" else _POLL_S
            time.sleep(base + (reserved * 3))   # back off while a local final holds decode slots

        return {"session_id": session_id, "status": "done", "segments": emitted,
                "engine": "cloud" if use_cloud else "local"}
    finally:
        if r is not None:
            try:
                r.eval(_LUA_RELEASE, 1, lock_key, token)
            except Exception:  # noqa: BLE001
                pass


def _incremental_pass(*, db_factory, cdir, session_id, present, prompt, use_cloud,
                      resolved, event_type, embargo_at, cfg_json):
    """Delta-only transcription of the NEW audio since the last cycle — O(new)
    per cycle instead of O(whole-call). Returns the FULL revised interim segment
    list (idx 0..N absolute) or ``None`` to signal the caller to fall back to the
    robust whole-decode path.

    NOTE: returns ``None`` until the incremental WebM-window decode strategy is
    validated against real MediaRecorder chunks (the ``live_incremental_transcription``
    flag stays OFF until then). The seam is here so enabling it is a one-function
    change once the capture test confirms timestamp correctness (scenario A vs B)."""
    return None


def _event_dict(ev) -> dict:
    when = ev.starts_at.strftime("%d %b %Y %H:%M UTC") if ev.starts_at else ""
    return {"title": ev.title, "company": ev.company, "ticker": ev.ticker,
            "event_type": ev.event_type, "when": when}


def _set_progress(r, event_id: str, pct: int, note: str) -> None:
    """Publish coarse post-call progress so the UI can show a bar, not a spinner."""
    if r is None:
        return
    try:
        import json

        r.set(f"live:{event_id}:progress", json.dumps({"pct": pct, "note": note}), ex=3600)
    except Exception:  # noqa: BLE001
        pass


@celery_app.task(bind=True, name="workers.live_tasks.process_event")
def process_event(self, event_id: str) -> dict:
    """Post-call pipeline (DOCS 17 §5): finalize audio → resolve the transcription
    engine → transcribe → structure → write final segments + the ``live_artifacts``
    row → event ``ready``. A LOCAL (embargoed) final reserves decode slots so it
    never oversubscribes the box on top of live panes; a Gemini final reserves
    nothing (~0 local CPU). The admission slot is released in a ``finally`` so an
    error anywhere in the pipeline can never leak it."""
    import contextlib
    import os
    import tempfile

    from sqlalchemy import select

    from app.database import SessionLocal
    from app.live import asr, media, structuring, transcription
    from app.models.live_event import LiveArtifact, LiveEvent, LiveSession, LiveSlide, LiveTranscriptSegment

    r = _redis()
    _set_progress(r, event_id, 5, "Finalising audio")
    session_id = None

    try:
        with SessionLocal() as db:
            ev = db.get(LiveEvent, event_id)
            if ev is None:
                return {"event_id": event_id, "status": "no_event"}
            sess = db.execute(
                select(LiveSession).where(LiveSession.event_id == ev.id)
                .order_by(LiveSession.started_at.desc()).limit(1)
            ).scalar_one_or_none()
            feed_keys = list(ev.feed_keys or [])
            event_type, embargo_at, cfg_json = ev.event_type, ev.embargo_at, dict(ev.config or {})
            ev_dict = _event_dict(ev)
            session_id = str(sess.id) if sess else None
            slides = []
            if sess is not None:
                slides = [{"id": str(s.id), "ts_ms": s.ts_ms} for s in db.execute(
                    select(LiveSlide).where(LiveSlide.session_id == sess.id, LiveSlide.hidden.is_(False))
                    .order_by(LiveSlide.idx.asc())
                ).scalars().all()]

        # 1. finalize audio — concat the in-order chunk files → one webm → MinIO
        audio_path, audio_key = None, None
        if session_id:
            cdir = media.chunk_dir(event_id, session_id)
            present = sorted(int(p.stem) for p in cdir.glob("*.webm")) if cdir.exists() else []
            tmp = tempfile.NamedTemporaryFile(suffix=".webm", delete=False)
            try:
                for seq in present:
                    tmp.write((cdir / f"{seq}.webm").read_bytes())
                tmp.flush(); tmp.close()
                audio_path = tmp.name
                try:
                    audio_key = media.audio_key(event_id, session_id)
                    with open(audio_path, "rb") as fh:
                        media.put_object(audio_key, fh.read(), "audio/webm")
                except Exception as exc:  # noqa: BLE001 — MinIO down must not lose the transcript
                    logger.warning("process_event(%s): audio upload failed: %s", event_id, exc)
            except Exception:  # noqa: BLE001
                audio_path = None

        labels = ", ".join(feed_keys)
        engine_used, model_used, cost, err = "", "", 0.0, None
        payload: dict = {}
        headline = so_what = ""

        try:
            if audio_path is None:
                raise RuntimeError("no audio to transcribe")
            cfg = transcription.resolve_transcription_engine(
                "primary", event_type=event_type, embargo_at=embargo_at, event_config=cfg_json)
            want_structured = cfg["engine"] == "gemini"
            _set_progress(r, event_id, 20, f"Transcribing ({cfg['engine']})")

            # A LOCAL (force-local/embargoed) final reserves decode slots so interim
            # panes degrade gracefully; the Gemini cloud path reserves nothing.
            reservation = (asr.reserve_decode_slots(2) if cfg["engine"] == "faster_whisper"
                           else contextlib.nullcontext())
            with reservation:
                res = transcription.transcribe(
                    audio_path, role="primary", event_type=event_type, embargo_at=embargo_at,
                    event_config=cfg_json, images=None, want_structured=want_structured)
            engine_used, model_used, cost = res["engine"], res["model"], res.get("cost_usd", 0.0)
            segments = res["segments"]
            _set_progress(r, event_id, 70, "Structuring")

            if res.get("structured"):                                  # Gemini one-call path
                payload = structuring.coerce_gemini_structured(res["structured"], feed_keys)
                exec_obj = structuring.s7_exec_summary(payload["metrics"], payload["qa_pairs"], payload["highlights"], labels)
                payload["exec_summary"] = exec_obj["exec_summary"] or payload.get("exec_summary", "")
                headline, so_what = exec_obj["headline"], exec_obj["so_what"]
                payload["sections"] = structuring.s9_slide_alignment(payload["sections"], slides)
                payload["full_md"] = structuring.s8_assemble(
                    ev_dict, {"headline": headline, "exec_summary": payload["exec_summary"], "so_what": so_what},
                    payload["metrics"], payload["sections"], payload["qa_pairs"], payload["highlights"], payload["speakers"])
            else:                                                      # local-Whisper path → S1-S9
                payload = structuring.run_structuring(
                    segments, event=ev_dict, feed_keys=feed_keys, feed_labels=labels, slides=slides)
                headline, so_what = payload.pop("headline", ""), payload.pop("so_what", "")
        except Exception as exc:  # noqa: BLE001 — never leave the event stuck in 'processing'
            logger.warning("process_event(%s) failed: %s", event_id, exc)
            err = str(exc)
            segments = []
            payload = {"sections": [], "qa_pairs": [], "metrics": [], "highlights": [],
                       "speakers": [], "exec_summary": "", "full_md": ""}
        finally:
            if audio_path:
                try:
                    os.unlink(audio_path)
                except OSError:
                    pass

        _set_progress(r, event_id, 90, "Saving")
        # 2. persist final segments + the artifact; flip the event to 'ready'
        with SessionLocal() as db:
            ev = db.get(LiveEvent, event_id)
            if ev is None:
                return {"event_id": event_id, "status": "no_event"}
            if session_id and segments:
                for idx, s in enumerate(segments):
                    db.add(LiveTranscriptSegment(
                        session_id=session_id, source="final", idx=idx,
                        t0_ms=int(s.get("t0_ms", 0)), t1_ms=int(s.get("t1_ms", 0)),
                        text=s.get("text", ""), speaker=s.get("speaker"), is_final=True))
            if session_id and audio_key:
                sess2 = db.get(LiveSession, session_id)
                if sess2 is not None:
                    sess2.audio_key = audio_key
                    sess2.status = "done"
            existing = db.execute(
                select(LiveArtifact).where(LiveArtifact.event_id == ev.id)
                .order_by(LiveArtifact.version.desc()).limit(1)
            ).scalar_one_or_none()
            version = 1 if existing is None else (existing.version if existing.status == "draft" else existing.version + 1)
            art = existing if (existing is not None and existing.status == "draft") else LiveArtifact(event_id=ev.id, version=version)
            art.status = "draft"
            art.exec_summary = payload.get("exec_summary", "")
            art.sections = payload.get("sections", [])
            art.qa_pairs = payload.get("qa_pairs", [])
            art.metrics = payload.get("metrics", [])
            art.highlights = payload.get("highlights", [])
            art.speakers = payload.get("speakers", [])
            art.full_md = payload.get("full_md", "")
            art.llm_meta = {"engine": engine_used, "model": model_used, "cost_usd": cost,
                            "summary": {"headline": headline, "so_what": so_what},
                            **({"error": err} if err else {})}
            if art is not existing:
                db.add(art)
            ev.status = "ready"
            db.commit()

        _set_progress(r, event_id, 100, "Ready")
        return {"event_id": event_id, "status": "ready", "engine": engine_used,
                "qa_pairs": len(payload.get("qa_pairs", [])), "error": err}
    finally:
        # Release the admission slot no matter how the pipeline exited (review must-fix).
        _release_admission(r, session_id)


@celery_app.task(bind=True, name="workers.live_tasks.live_calendar_sweep")
def live_calendar_sweep(self) -> dict:
    """Hourly hygiene (DOCS 11 §3): resurrect orphaned live loops, flag stalled
    sessions, and reconcile leaked admission entries. For every open session whose
    loop-lock has expired, re-dispatch ``session_transcriber``; a session with no
    fresh chunk in 5 min (INCLUDING one that never received chunk 0) is marked
    ``stalled``; any admission SET entry whose session is gone/closed is dropped."""
    import datetime as _dt

    from sqlalchemy import select

    from app.database import SessionLocal
    from app.models.live_event import LiveAudioChunk, LiveSession

    r = _redis()
    resurrected, stalled, reclaimed = 0, 0, 0
    now = _dt.datetime.now(_dt.timezone.utc)
    with SessionLocal() as db:
        open_sessions = db.execute(
            select(LiveSession).where(LiveSession.status.in_(_OPEN_STATUSES))
        ).scalars().all()
        for sess in open_sessions:
            sid = str(sess.id)
            has_lock = False
            if r is not None:
                try:
                    has_lock = bool(r.exists(f"live:{sid}:loop"))
                except Exception:  # noqa: BLE001
                    has_lock = False
            last_chunk_at = db.execute(
                select(LiveAudioChunk.received_at).where(LiveAudioChunk.session_id == sess.id)
                .order_by(LiveAudioChunk.received_at.desc()).limit(1)
            ).scalar_one_or_none()
            # Coalesce onto session start so a session that NEVER got a chunk also
            # stalls (its admission slot is otherwise leaked — review must-fix).
            reference = last_chunk_at or sess.started_at
            starved = reference is not None and (now - reference).total_seconds() > 300
            if starved and sess.status == "recording":
                sess.status = "stalled"
                stalled += 1
            if not has_lock and not starved:
                try:
                    session_transcriber.delay(sid)
                    resurrected += 1
                except Exception as exc:  # noqa: BLE001
                    logger.warning("live_calendar_sweep: re-dispatch %s failed: %s", sid, exc)
        db.commit()

        # Reconcile leaked admission entries: any sid in the SETs whose session is
        # gone or no longer open no longer holds a slot.
        if r is not None:
            try:
                for raw in r.smembers("live:active_sessions"):
                    sid = raw.decode() if isinstance(raw, bytes) else raw
                    s = db.get(LiveSession, sid)
                    if s is None or s.status not in _OPEN_STATUSES:
                        _release_admission(r, sid)
                        reclaimed += 1
            except Exception:  # noqa: BLE001
                pass
    return {"status": "ok", "resurrected": resurrected, "stalled": stalled, "reclaimed": reclaimed}

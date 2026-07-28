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
#
# 2026-07-21 incident: was 300_000 (5 min). A single window's Gemini call could
# (and did) block for 5-17 minutes with nothing renewing the lock mid-call — only
# _heartbeat() at the TOP of each window, never during the blocking API call
# itself. The lock silently expired, the loop read that as "lock stolen" and
# exited CLEANLY (no error, no crash) — which is exactly why this looked like
# nothing had gone wrong: the task just quietly stopped 23 minutes before the call
# ended. Now bounded on two sides: _gemini_with_retry renews the lock before each
# attempt (see `heartbeat=`), and this TTL is raised to give comfortable margin
# even so — request timeouts + a smaller token budget (app/config.py) mean a
# single attempt should no longer approach either number.
_LOCK_TTL_MS = 600_000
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
    # Gemini-only mode: run the PROGRESSIVE loop — as each ~10-min window of audio
    # accumulates during the call, Gemini transcribes it in the background and writes
    # it to the live pane (no local model). process_event only handles the final
    # partial window at /end, so the artifact is ready in seconds.
    if settings.live_gemini_only:
        return _gemini_progressive_loop(session_id)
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
    """Delta-only interim transcription: re-ASR ONLY the last
    ``live_incremental_window_s`` of audio each cycle and REUSE the frozen prefix
    (interim segments already committed before the window) instead of re-decoding
    the whole call every cycle — turning per-cycle cost from O(call) into
    O(window), which is what lets the box sustain 4-5 concurrent LOCAL panes on
    long calls. Returns the FULL revised interim segment list (absolute ms) or
    ``None`` to fall back to the robust whole-decode path.

    Correctness rests on PyAV being able to SEEK the concatenated MediaRecorder
    WebM to (duration - window) and decode forward with correct absolute
    timestamps (scenario A vs B). That is what the off-peak capture gate validates;
    until it passes, ``live_incremental_transcription`` stays OFF and this is never
    called. It is written to FAIL SAFE: any uncertainty (short call, seek error, no
    frozen prefix yet, PyAV/numpy missing) returns ``None`` → whole-decode, so a
    wrong assumption degrades to the proven path, never to corrupt/missing text."""
    import os
    import tempfile

    try:
        import av
        import av.audio.resampler
        import numpy as np
    except Exception:  # noqa: BLE001 — PyAV/numpy unavailable → whole-decode
        return None

    window_s = max(30, settings.live_incremental_window_s)
    min_call_s = max(window_s, settings.live_incremental_min_call_s)

    tmp = tempfile.NamedTemporaryFile(suffix=".webm", delete=False)
    try:
        for i in present:
            p = cdir / f"{i}.webm"
            if p.exists():
                tmp.write(p.read_bytes())
        tmp.flush()
        tmp.close()

        # Decode ONLY the tail window via seek → float32 mono@16k samples.
        try:
            container = av.open(tmp.name)
        except Exception:  # noqa: BLE001
            return None
        try:
            astream = next((s for s in container.streams if s.type == "audio"), None)
            if astream is None:
                return None
            duration_s = float(container.duration) / 1_000_000 if container.duration else 0.0
            if duration_s <= 0 and astream.duration and astream.time_base:
                duration_s = float(astream.duration * astream.time_base)
            if duration_s < min_call_s:
                return None   # short call — whole-decode is cheap enough

            cutoff_s = max(0.0, duration_s - window_s)
            try:
                container.seek(int(cutoff_s * 1_000_000), backward=True, any_frame=False)
            except Exception:  # noqa: BLE001 — seek unsupported/inaccurate → whole-decode
                return None

            resampler = av.audio.resampler.AudioResampler(format="s16", layout="mono", rate=16000)
            pcm = bytearray()
            first_pts_s = None
            for frame in container.decode(astream):
                if first_pts_s is None and frame.pts is not None and frame.time_base is not None:
                    first_pts_s = float(frame.pts * frame.time_base)
                for rframe in resampler.resample(frame):
                    pcm += bytes(rframe.planes[0])
            if not pcm:
                return None
            samples = np.frombuffer(bytes(pcm), dtype=np.int16).astype(np.float32) / 32768.0
        finally:
            container.close()

        window_start_ms = int((first_pts_s if first_pts_s is not None else cutoff_s) * 1000)

        # Frozen prefix: interim segments already committed before the window start.
        # Without one (first pass), bootstrap via whole-decode so the prefix exists.
        from sqlalchemy import select as _sel

        from app.models.live_event import LiveTranscriptSegment as _Seg
        with db_factory() as db:
            frozen = [
                {"t0_ms": s.t0_ms, "t1_ms": s.t1_ms, "text": s.text}
                for s in db.execute(
                    _sel(_Seg).where(
                        _Seg.session_id == session_id, _Seg.source == "live",
                        _Seg.t1_ms <= window_start_ms,
                    ).order_by(_Seg.idx.asc())
                ).scalars().all()
            ]
        if not frozen:
            return None

        # ASR only the window (greedy, shared model, gate-bounded).
        from app.live import asr
        tail = asr.transcribe_samples(
            samples, model=settings.live_interim_asr_model,
            cpu_threads=settings.live_interim_cpu_threads,
            num_workers=settings.live_max_concurrent_decodes,
            beam_size=settings.live_interim_beam_size,
            initial_prompt=prompt, condition_on_previous_text=False)
        for t in tail:
            t["t0_ms"] += window_start_ms
            t["t1_ms"] += window_start_ms

        merged = frozen + tail
        merged.sort(key=lambda s: s["t0_ms"])
        return merged
    except Exception as exc:  # noqa: BLE001 — ANY incremental failure → whole-decode
        logger.debug("_incremental_pass fallback (%s)", exc)
        return None
    finally:
        try:
            os.unlink(tmp.name)
        except OSError:
            pass


# ── Gemini PROGRESSIVE windowed transcription (during-call; gemini-only) ──────
def _record_window(session_id: str, w0_ms: int, w1_ms: int, structured: dict) -> None:
    """Persist one processed window's structured result on session.stats.gemini_windows
    (restart-safe: the loop + the /end merge both read this)."""
    from app.database import SessionLocal
    from app.models.live_event import LiveSession
    with SessionLocal() as db:
        sess = db.get(LiveSession, session_id)
        if sess is None:
            return
        stats = dict(sess.stats or {})
        wins = list(stats.get("gemini_windows", []))
        wins.append({"w0_ms": w0_ms, "w1_ms": w1_ms, "structured": structured})
        stats["gemini_windows"] = wins
        sess.stats = stats
        db.commit()


def _windows_on_current_grid(wins: list, step_ms: int, window_ms: int) -> list:
    """Keep only the in-call windows that were recorded on the CURRENT window/step grid.

    Windows recorded under a different `live_gemini_window_s` sit on a different grid.
    Merging them with backfill windows tiled on the current grid double-covers the call,
    and `_merge_windows` then normalises every part to the CURRENT window length — so a
    retained 300s window's segments get squeezed into 60s (5 minutes of speech stacked
    into the opening minute of each block) while the backfill re-transcribes the same
    audio in the right place. The seam dedup cannot repair that: the two copies land far
    more than its 4s tolerance apart, so the shipped artifact carries every passage twice.

    Testing `w0_ms % step_ms` ALONE is not sufficient — it silently passes whenever the
    new step DIVIDES the old one. 300s -> 60s is exactly that case: the old starts
    0/300000/600000 are all multiples of 60000, so every stale window would be kept and
    the guard's warning would never fire. The recorded LENGTH is the reliable test:
    `_record_window` always stores the full `w1_ms = w0_ms + window_s` (there is no
    partial tail window), so an exact length match is safe. A row with no usable `w1_ms`
    is treated as unknown-grid and dropped — re-transcribing a span is cheap and correct,
    merging a mismatched one corrupts the client-facing transcript.
    """
    out = []
    for w in wins:
        w0 = int(w.get("w0_ms", 0) or 0)
        w1 = int(w.get("w1_ms", 0) or 0)
        if w0 % step_ms == 0 and (w1 - w0) == window_ms:
            out.append(w)
    return out


def _write_live_segments(session_id: str, offset_ms: int, structured: dict, *,
                         window_ms: int | None = None) -> int:
    """Append a window's transcript to live_transcript_segments (source='live'), offset
    to absolute call time, for the Studio/Review live pane.

    ``window_ms`` clamps each in-window timestamp to the window length before offsetting.
    Gemini sometimes extrapolates timestamps past the audio it was given (the symptom:
    a 36:47 call whose transcript ran to 51:50). The window length is a hard physical
    bound, so clamping keeps absolute call time honest and monotonic across windows.
    """
    from sqlalchemy import func as _func
    from sqlalchemy import select as _sel
    from sqlalchemy.dialects.postgresql import insert as pg_insert

    from app.database import SessionLocal
    from app.models.live_event import LiveTranscriptSegment
    segs = structured.get("transcript") or []
    if not segs:
        return 0

    def _clamp(v: int) -> int:
        v = max(0, int(v))
        return min(v, window_ms) if window_ms else v

    with SessionLocal() as db:
        base = (db.execute(_sel(_func.coalesce(_func.max(LiveTranscriptSegment.idx), -1)).where(
            LiveTranscriptSegment.session_id == session_id,
            LiveTranscriptSegment.source == "live")).scalar_one()) + 1
        for j, s in enumerate(segs):
            db.execute(pg_insert(LiveTranscriptSegment.__table__).values(
                session_id=session_id, source="live", idx=base + j,
                t0_ms=_clamp(s.get("t0_ms", 0)) + offset_ms, t1_ms=_clamp(s.get("t1_ms", 0)) + offset_ms,
                text=s.get("text", ""), speaker=s.get("speaker"), is_final=False,
            ).on_conflict_do_nothing(index_elements=["session_id", "source", "idx"]))
        db.commit()
    return len(segs)


def _set_interim(session_id: str, **fields) -> None:
    """Merge progress/diagnostic fields into ``live_sessions.stats['interim']``.

    This is the ONLY channel by which the in-call loop tells anyone what it is doing.
    Before this existed every failure mode (no ffmpeg, no key, lock held, Gemini error,
    unparseable JSON) returned or continued silently, and the Studio pane could not
    distinguish "still working" from "died 30 minutes ago" — they both render as an
    empty transcript. The API surfaces this on the existing /segments health block.
    """
    import datetime as _dt

    from app.database import SessionLocal
    from app.models.live_event import LiveSession
    try:
        with SessionLocal() as db:
            sess = db.get(LiveSession, session_id)
            if sess is None:
                return
            stats = dict(sess.stats or {})
            interim = dict(stats.get("interim") or {})
            interim.update(fields)
            interim["updated_at"] = _dt.datetime.now(_dt.timezone.utc).isoformat()
            stats["interim"] = interim
            sess.stats = stats
            db.commit()
    except Exception as exc:  # noqa: BLE001 — diagnostics must never break the loop
        logger.debug("_set_interim(%s) failed: %s", session_id, exc)


def _mark_chunks_transcribed(session_id: str, upto_seq: int) -> None:
    """Mark chunks covered by a completed window as transcribed.

    Drives ``transcribed_seq``/``lag_ms`` in the health block. The Gemini loop never did
    this (only the now-dead faster-whisper path did), so ``transcribed_seq`` sat at -1
    forever, ``lag_ms`` grew without bound, and the Studio's ASR light was amber on every
    call regardless of health — exactly what the operator saw.
    """
    from sqlalchemy import update as _upd

    from app.database import SessionLocal
    from app.models.live_event import LiveAudioChunk
    try:
        with SessionLocal() as db:
            db.execute(_upd(LiveAudioChunk).where(
                LiveAudioChunk.session_id == session_id,
                LiveAudioChunk.seq <= upto_seq,
            ).values(transcribed=True))
            db.commit()
    except Exception as exc:  # noqa: BLE001
        logger.debug("_mark_chunks_transcribed(%s) failed: %s", session_id, exc)


def _gemini_progressive_loop(session_id: str) -> dict:
    """Gemini-only during-call loop: cut each FULL ~10-min window from the growing chunk
    prefix (ffmpeg), transcribe+structure it with Gemini (using the event vocabulary),
    write it to the live pane, and stash it on session.stats for the fast /end merge.
    One loop per session (Redis lock); restart-safe (resumes from recorded windows)."""
    import os
    import tempfile
    import time
    import uuid

    from app.database import SessionLocal
    from app.live import media, transcription
    from app.models.live_event import LiveEvent, LiveSession

    if not transcription._ffmpeg_available():
        # Was a bare silent return — the pane then looks identical to "nobody spoke yet".
        logger.error("progressive(%s): ffmpeg/ffprobe missing in this image — live pane "
                     "will stay empty; /end will end-window instead", session_id)
        _set_interim(session_id, state="error", last_error="ffmpeg/ffprobe not installed")
        return {"session_id": session_id, "status": "no_ffmpeg"}

    r = _redis()
    lock_key = f"live:{session_id}:loop"
    token = uuid.uuid4().hex
    if r is not None:
        try:
            if not r.set(lock_key, token, nx=True, px=_LOCK_TTL_MS):
                # Normal on a resume (go_live re-dispatches for an already-open session),
                # so INFO not ERROR — but never again completely silent.
                logger.info("progressive(%s): another loop already holds the lock", session_id)
                return {"session_id": session_id, "status": "already_running"}
        except Exception as exc:  # noqa: BLE001
            logger.debug("progressive(%s): lock set failed (%s)", session_id, exc)
            r = None

    def _heartbeat() -> bool:
        if r is None:
            return True
        try:
            return bool(r.eval(_LUA_REFRESH, 1, lock_key, token, _LOCK_TTL_MS))
        except Exception:  # noqa: BLE001
            return True

    window_s = max(60, settings.live_gemini_window_s)
    overlap_s = max(0, min(settings.live_gemini_overlap_s, window_s // 2))
    step = max(60, window_s - overlap_s)
    try:
        with SessionLocal() as db:
            sess = db.get(LiveSession, session_id)
            if sess is None:
                return {"session_id": session_id, "status": "no_session"}
            ev = db.get(LiveEvent, sess.event_id)
            event_id = str(ev.id)
            # Auto-seed the ASR glossary for the IN-CALL windows too (they are the bulk of
            # the shipped transcript). Typed terms win; indication assets/trials fill in.
            from app import indications as _indications
            vocab = _indications.live_glossary(
                db, list(ev.feed_keys or []), ev.company, (ev.config or {}).get("vocabulary"))
            # Length-aware: a loop RESUMED across a window-size change (celery restart or
            # live_calendar_sweep re-arming the task) must not treat windows recorded on
            # the old grid as done — it would skip their starts and re-transcribe the rest
            # of the span on the new grid, duplicating the live pane. See
            # _windows_on_current_grid.
            done = {int(w["w0_ms"]) for w in _windows_on_current_grid(
                list((sess.stats or {}).get("gemini_windows", [])),
                int(step * 1000), int(window_s * 1000))}

        # Resolve through the normal resolver so a key saved in Transcription Settings is
        # honoured (it decrypts the DB row and falls back to the env key). This used to
        # call _effective_transcription_key("gemini", None), which is env-ONLY — so a key
        # pasted into the UI silently had no effect on Live Events.
        _resolved = transcription.resolve_transcription_engine("live")
        api_key = transcription._effective_transcription_key("gemini", _resolved.get("api_key"))
        if not api_key:
            logger.error("progressive(%s): no Gemini API key (neither Transcription "
                         "Settings nor GEMINI_API_KEY) — live pane will stay empty", session_id)
            _set_interim(session_id, state="error", last_error="Gemini API key not configured")
            return {"session_id": session_id, "status": "no_gemini_key"}
        model = _resolved.get("model") or transcription.ENGINE_DEFAULT_MODEL["gemini"]
        eng = transcription.GeminiEngine({"model": model}, api_key=api_key)
        prompt = transcription.prompt_with_vocab(vocab)
        emitted = 0

        # Scheduling is driven by the CHUNK COUNT, never by a container-duration probe.
        # MediaRecorder writes streaming WebM with no duration element, so ffprobe returns
        # N/A on the concatenated prefix; the old `duration_s > 0` gate was therefore false
        # for an entire 36-minute call and not one window ever fired. Chunk count is exact
        # (the recorder emits a fixed timeslice) and costs nothing to read.
        chunk_s = max(1, settings.live_chunk_seconds)
        _set_interim(session_id, state="starting", engine=f"gemini/{model}",
                     window_s=window_s, step_s=step, windows_done=len(done), last_error=None)

        while True:
            if not _heartbeat():
                break
            with SessionLocal() as db:
                sess = db.get(LiveSession, session_id)
                if sess is None:
                    break
                status = sess.status

            cdir = media.chunk_dir(event_id, session_id)
            present = sorted(int(p.stem) for p in cdir.glob("*.webm")) if cdir.exists() else []
            captured_s = len(present) * chunk_s

            # Which fully-elapsed windows are still outstanding?
            pending: list[float] = []
            w0 = 0.0
            while w0 + window_s <= captured_s:
                if int(w0 * 1000) not in done:
                    pending.append(w0)
                w0 += step
            next_window_at_s = max(0.0, (w0 + window_s) - captured_s)

            _set_interim(
                session_id,
                state=("transcribing" if pending else ("waiting_for_audio" if captured_s < window_s else "ok")),
                captured_s=int(captured_s), chunks=len(present),
                windows_done=len(done), windows_pending=len(pending),
                next_window_in_s=int(next_window_at_s),
            )

            # Only pay for the concat when there is actually a window to cut. Chunk 0
            # carries the WebM header and the rest are continuation clusters, so the
            # stream is only decodable from 0 — hence concat-from-0 rather than a
            # per-window slice; skipping it when idle avoids re-copying the whole call
            # every cycle on a CPU-constrained box.
            full_path = None
            if pending:
                tmp = tempfile.NamedTemporaryFile(suffix=".webm", delete=False)
                try:
                    for i in present:
                        p = cdir / f"{i}.webm"
                        if p.exists():
                            tmp.write(p.read_bytes())
                    tmp.flush()
                    tmp.close()
                    full_path = tmp.name
                except Exception as exc:  # noqa: BLE001
                    logger.warning("progressive(%s): chunk concat failed: %s", session_id, exc)
                    _set_interim(session_id, state="error", last_error=f"chunk concat failed: {exc}")
                    full_path = None

            if full_path:
                for w0 in pending:
                    w0_ms = int(w0 * 1000)
                    _heartbeat()
                    try:
                        win = transcription._cut_audio_window(full_path, w0, w0 + window_s)
                        try:
                            st = _gemini_with_retry(eng, win, prompt, f"window @{int(w0)}s",
                                                    heartbeat=_heartbeat)
                        finally:
                            try:
                                os.unlink(win)
                            except OSError:
                                pass
                        if st:
                            n = _write_live_segments(session_id, w0_ms, st,
                                                     window_ms=int(window_s * 1000))
                            if n:
                                _record_window(session_id, w0_ms, int((w0 + window_s) * 1000), st)
                                emitted += n
                                done.add(w0_ms)
                                _mark_chunks_transcribed(session_id, int((w0 + window_s) / chunk_s) - 1)
                                # Billed audio is derivable from the window count (each
                                # completed window is exactly window_s of audio sent to
                                # Gemini), so it survives a loop restart for free — `done`
                                # is itself restored from stats.
                                _set_interim(session_id, state="ok", windows_done=len(done),
                                             audio_s=int(len(done) * window_s), last_error=None)
                                logger.info("progressive window @%.0fs done (session %s, +%d segments)",
                                            w0, session_id, n)
                            else:
                                # Structured but no transcript (silence, or a model miss).
                                # Do NOT retire the window — retrying is cheap and a
                                # permanently-retired window is a permanent hole in both
                                # the pane and the /end merge.
                                logger.warning("progressive window @%.0fs returned no transcript "
                                               "(session %s) — will retry", w0, session_id)
                                _set_interim(session_id, last_error=f"window @{int(w0)}s: empty transcript")
                        else:
                            # Unparseable / truncated / safety-blocked Gemini reply. This
                            # used to be a silent no-op with no else branch at all.
                            logger.warning("progressive window @%.0fs: Gemini returned no usable "
                                           "JSON (session %s) — will retry", w0, session_id)
                            _set_interim(session_id, last_error=f"window @{int(w0)}s: unparseable model reply")
                    except Exception as exc:  # noqa: BLE001 — a bad window must not kill the loop
                        logger.warning("progressive window @%.0fs failed: %s", w0, exc)
                        # Name a quota failure for what it is. "429 RESOURCE_EXHAUSTED …"
                        # in the UI is noise; an analyst needs to know the transcript will
                        # have holes and why. The window is NOT marked done, so the loop
                        # retries it and finalize backfills whatever is still missing.
                        if _is_quota_error(exc):
                            _set_interim(session_id, state="error", last_error=(
                                "Gemini quota exceeded — this call's transcript will have gaps. "
                                "The API key's project is rate-limited (check its billing tier)."))
                        else:
                            _set_interim(session_id, last_error=f"window @{int(w0)}s: {exc}")
                try:
                    os.unlink(full_path)
                except OSError:
                    pass

            if status not in _OPEN_STATUSES:
                break
            time.sleep(max(10, settings.live_gemini_progress_poll_s))

        _set_interim(session_id, state="done", windows_done=len(done))
        return {"session_id": session_id, "status": "done", "windows": len(done), "segments": emitted}
    finally:
        if r is not None:
            try:
                r.eval(_LUA_RELEASE, 1, lock_key, token)
            except Exception:  # noqa: BLE001
                pass


def _finalize_progressive(session_id: str, audio_path, cfg_json: dict, model: str) -> dict | None:
    """At /end: merge the during-call windows (session.stats.gemini_windows) with the
    FINAL partial window (one more Gemini call), so the artifact is ready in seconds.
    Returns merged structured, or None if no progressive windows ran (caller falls back
    to full end-windowing)."""
    import os
    import time

    from app.database import SessionLocal
    from app.live import transcription
    from app.models.live_event import LiveSession

    with SessionLocal() as db:
        sess = db.get(LiveSession, session_id)
        wins = list((sess.stats or {}).get("gemini_windows", [])) if sess else []
    if not wins:
        return None

    window_s = max(60, settings.live_gemini_window_s)
    overlap_s = max(0, min(settings.live_gemini_overlap_s, window_s // 2))
    step = max(60, window_s - overlap_s)
    # In-call windows recorded under a DIFFERENT window/overlap setting sit on a different
    # grid (overlap=30 → w0 at 0/270/540…; overlap=0 → 0/300/600…). Merging those with
    # backfill windows tiled on the CURRENT grid re-creates exactly the seam duplication
    # that setting change removed — the two grids double-cover most of the call. So drop
    # the misaligned ones and let the backfill re-transcribe those spans on the current
    # grid. Matters for any session captured before the change and finalized after it.
    step_ms = int(step * 1000)
    aligned = _windows_on_current_grid(wins, step_ms, int(window_s * 1000))
    if len(aligned) != len(wins):
        logger.warning("finalize(%s): dropping %d/%d in-call window(s) tiled on a stale "
                       "grid (step is now %ds) — re-transcribing those spans",
                       session_id, len(wins) - len(aligned), len(wins), int(step))
        wins = aligned
    parts = [(int(w["w0_ms"]), w["structured"]) for w in wins]

    duration_s = transcription._audio_duration_s(audio_path) if audio_path else 0.0
    # Tail-window start = one step PAST the last window that fits a full window in the
    # audio. It must be derived from the audio duration, NOT from max(in-call w0) — the
    # backfill below covers everything up to the last full window, so anchoring the tail
    # to the in-call max (which stops wherever the live loop died) made the "tail" a
    # giant 40-min redundant window that normalization compressed, silently dropping the
    # true last few minutes of the call (2026-07-21: content past ~4080s of a 4340s call
    # went missing). Computed with the SAME 0/step/2step tiling the backfill uses.
    next_start = 0.0
    _w = 0.0
    while _w + window_s <= duration_s:
        next_start = _w + step
        _w += step
    if duration_s > 0 and transcription._ffmpeg_available():
        _resolved = transcription.resolve_transcription_engine("primary")
        api_key = transcription._effective_transcription_key("gemini", _resolved.get("api_key"))
        eng = transcription.GeminiEngine({"model": model}, api_key=api_key)
        prompt = transcription.prompt_with_vocab((cfg_json or {}).get("vocabulary"))

        # BACKFILL any window the in-call loop never completed (quota 429s, transient
        # errors). Previously finalize only filled FORWARD from max(w0)+step, so a window
        # that failed mid-call stayed a permanent hole in the shipped transcript — that is
        # the 64s gap observed on the Novartis call.
        #
        # 2026-07-21 incident: this loop had NO time limit. 8 missing windows, several
        # pathological (see live_gemini_thinking_budget), and the task was still running
        # 41 minutes in when it had to be killed by hand. It would eventually have hit the
        # task's own 7500s hard Celery limit and been SIGKILLed — losing every window
        # already recovered, not just the slow one, and leaving the event stuck in
        # "processing" with no artifact at all. Now: a wall-clock budget. Once spent, ship
        # whatever was recovered and log the rest as a known gap instead of gambling the
        # whole task on finishing every window.
        have = {int(w["w0_ms"]) for w in wins}
        missing: list[float] = []
        w0 = 0.0
        while w0 + window_s <= duration_s:
            if int(w0 * 1000) not in have:
                missing.append(w0)
            w0 += step
        backfill_deadline = time.monotonic() + max(60, settings.live_gemini_backfill_budget_s)
        backfilled = 0
        _set_interim(session_id, state="backfilling", backfill_done=0, backfill_total=len(missing))
        for m0 in missing:
            if time.monotonic() > backfill_deadline:
                skipped = len(missing) - backfilled
                logger.warning("backfill budget (%ds) exhausted — shipping with %d/%d windows "
                               "recovered, %d still missing (session %s)",
                               settings.live_gemini_backfill_budget_s, backfilled, len(missing),
                               skipped, session_id)
                _set_interim(session_id, last_error=f"backfill budget exhausted: {skipped} window(s) missing")
                break
            try:
                win = transcription._cut_audio_window(audio_path, m0, min(m0 + window_s, duration_s))
                try:
                    st = _gemini_with_retry(eng, win, prompt, f"backfill @{int(m0)}s")
                finally:
                    try:
                        os.unlink(win)
                    except OSError:
                        pass
                if st:
                    parts.append((int(m0 * 1000), st))
                    backfilled += 1
                    logger.info("backfilled missing window @%.0fs (session %s)", m0, session_id)
            except Exception as exc:  # noqa: BLE001 — a bad backfill must not lose the rest
                logger.warning("backfill window @%.0fs failed: %s", m0, exc)
            _set_interim(session_id, backfill_done=backfilled)

        # Tail: the audio after the last scheduled window. Kept INSIDE this block so it
        # shares `eng`/`prompt` — as a sibling `if` it would NameError the moment the two
        # conditions ever diverge.
        if duration_s - next_start > 5:
            try:
                win = transcription._cut_audio_window(audio_path, next_start, duration_s)
                try:
                    st = _gemini_with_retry(eng, win, prompt, "final tail")
                finally:
                    try:
                        os.unlink(win)
                    except OSError:
                        pass
                if st:
                    parts.append((int(next_start * 1000), st))
            except Exception as exc:  # noqa: BLE001
                logger.warning("final progressive window failed: %s", exc)

        # Billed audio = every window we actually sent (in-call + backfilled) plus the
        # tail, so Console → LLM Costs reflects the FULL cost of the call.
        _set_interim(session_id, audio_s=int(
            len(parts) * window_s + max(0.0, duration_s - next_start)))
    return transcription._merge_windows(parts)


def _is_quota_error(exc: Exception) -> bool:
    """True for a Gemini rate-limit / quota rejection (HTTP 429 RESOURCE_EXHAUSTED)."""
    s = str(exc)
    return "429" in s or "RESOURCE_EXHAUSTED" in s or "quota" in s.lower()


def _retry_delay_s(exc: Exception, default: float) -> float:
    """Honour the server's own retryDelay ('retryDelay': '37s') when it gives one."""
    import re as _re
    m = _re.search(r"'retryDelay':\s*'(\d+(?:\.\d+)?)s'", str(exc))
    if m:
        try:
            return min(120.0, float(m.group(1)) + 1.0)
        except ValueError:
            pass
    return default


def _gemini_with_retry(eng, win_path: str, prompt: str, label: str, *, attempts: int = 3,
                       heartbeat=None):
    """One window through Gemini, retrying transient failures — especially 429.

    A 429 used to drop the window on the floor: the Novartis call lost 3 windows (~15 min
    of audio) to per-day quota with no retry at all. Backing off and re-trying recovers a
    burst limit; a genuine per-DAY quota still fails, but it fails loudly and the caller
    records it so the transcript's gap is explained rather than mysterious.

    `heartbeat`, when given (the in-call loop's Redis-lock renewal closure), is called
    before EVERY attempt, not just the first — a multi-attempt window with backoff between
    tries could otherwise run long enough to let the loop's lock expire mid-retry even
    with the raised _LOCK_TTL_MS, since nothing was renewing it between attempts before.
    """
    import time as _t
    last: Exception | None = None
    for i in range(attempts):
        if heartbeat is not None:
            heartbeat()
        try:
            return eng.transcribe_window(win_path, prompt=prompt)
        except Exception as exc:  # noqa: BLE001
            last = exc
            if i == attempts - 1:
                break
            delay = _retry_delay_s(exc, default=2.0 * (2 ** i)) if _is_quota_error(exc) else 2.0 * (2 ** i)
            logger.warning("%s: %s (attempt %d/%d) — retrying in %.0fs",
                           label, "quota/429" if _is_quota_error(exc) else "error", i + 1, attempts, delay)
            _t.sleep(delay)
    if last:
        raise last
    return None


def _billed_cost_usd(session_id: str, engine: str) -> float:
    """Estimated $ for the audio this session actually sent to the cloud engine.

    The merged-window path cannot report a cost the way a single whole-file call does —
    the money was spent DURING the call, across N window calls. Without this the artifact
    reported $0.00 for every windowed call and Live Events contributed nothing at all to
    llm_usage, so transcription spend was invisible to admins.
    """
    from app.database import SessionLocal
    from app.live.engines import COST_RATES_USD_PER_HR
    from app.models.live_event import LiveSession
    try:
        with SessionLocal() as db:
            sess = db.get(LiveSession, session_id)
            audio_s = float(((sess.stats or {}).get("interim") or {}).get("audio_s") or 0.0)
        return (audio_s / 3600.0) * float(COST_RATES_USD_PER_HR.get(engine, 0.0))
    except Exception as exc:  # noqa: BLE001 — a cost figure must never fail the pipeline
        logger.debug("_billed_cost_usd(%s) failed: %s", session_id, exc)
        return 0.0


def _record_live_cost(event_id: str, workload: str, model: str, cost_usd: float) -> None:
    """Append the call's transcription spend to ``llm_usage`` (best-effort).

    Live Events previously wrote NOTHING here, so Console → LLM Costs showed pipeline
    spend only and silently under-reported the platform total.
    """
    if cost_usd <= 0:
        return
    from app.database import SessionLocal
    from app.llm_metering import record_llm_usage
    try:
        with SessionLocal() as db:
            record_llm_usage(db, workload, model=model, est_cost_usd=cost_usd)
            db.commit()
    except Exception as exc:  # noqa: BLE001
        logger.debug("_record_live_cost(%s) failed: %s", event_id, exc)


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


def _regenerate_stage(event_id: str, step: str) -> dict:
    """Re-run a SINGLE structuring stage over the EXISTING final segments and update
    just that field of the latest DRAFT artifact (drives the review Regenerate
    buttons, 05 §4) — no re-transcription. Content-stage regens also re-assemble
    full_md so the shipped text stays consistent. A missing/final artifact is a
    no-op (finalized versions are immutable)."""
    from sqlalchemy import select

    from app.database import SessionLocal
    from app.live import structuring
    from app.models.live_event import (
        LiveArtifact, LiveEvent, LiveSession, LiveSlide, LiveTranscriptSegment,
    )

    valid = {"structure", "sections", "speakers", "qa", "metrics", "highlights",
             "exec_summary", "assemble"}
    if step not in valid:
        return {"event_id": event_id, "status": "bad_step", "step": step}

    with SessionLocal() as db:
        ev = db.get(LiveEvent, event_id)
        if ev is None:
            return {"event_id": event_id, "status": "no_event"}
        art = db.execute(
            select(LiveArtifact).where(LiveArtifact.event_id == ev.id)
            .order_by(LiveArtifact.version.desc()).limit(1)
        ).scalar_one_or_none()
        if art is None or art.status != "draft":
            return {"event_id": event_id, "status": "no_draft_artifact"}

        feed_keys = list(ev.feed_keys or [])
        labels = ", ".join(feed_keys)
        ev_dict = _event_dict(ev)
        sess = db.execute(
            select(LiveSession).where(LiveSession.event_id == ev.id)
            .order_by(LiveSession.started_at.desc()).limit(1)
        ).scalar_one_or_none()
        segments, slides = [], []
        if sess is not None:
            segments = [{"t0_ms": s.t0_ms, "t1_ms": s.t1_ms, "text": s.text, "speaker": s.speaker}
                        for s in db.execute(
                            select(LiveTranscriptSegment).where(
                                LiveTranscriptSegment.session_id == sess.id,
                                LiveTranscriptSegment.source == "final")
                            .order_by(LiveTranscriptSegment.idx.asc())).scalars().all()]
            slides = [{"id": str(s.id), "ts_ms": s.ts_ms} for s in db.execute(
                select(LiveSlide).where(LiveSlide.session_id == sess.id, LiveSlide.hidden.is_(False))
                .order_by(LiveSlide.idx.asc())).scalars().all()]
        numbered = structuring._numbered(segments)
        meta = dict(art.llm_meta or {})

        if step == "structure":
            payload = structuring.run_structuring(
                segments, event=ev_dict, feed_keys=feed_keys, feed_labels=labels, slides=slides)
            art.sections = payload["sections"]
            art.qa_pairs = payload["qa_pairs"]
            art.metrics = payload["metrics"]
            art.highlights = payload["highlights"]
            art.speakers = payload["speakers"]
            art.exec_summary = payload["exec_summary"]
            art.full_md = payload["full_md"]
            meta["summary"] = {"headline": payload["headline"], "so_what": payload["so_what"]}
        elif step == "sections":
            art.sections = structuring.s9_slide_alignment(structuring.s1_sections(numbered), slides)
        elif step == "speakers":
            art.speakers = structuring.s3_speakers(numbered, ev.company)
        elif step == "qa":
            art.qa_pairs = structuring.s4_qa(numbered)
        elif step == "metrics":
            art.metrics = structuring.s5_metrics(numbered)
        elif step == "highlights":
            hl: list = []
            for fk in feed_keys:
                hl += structuring.s6_highlights(numbered, fk, labels)
            art.highlights = hl
        elif step == "exec_summary":
            exec_obj = structuring.s7_exec_summary(
                list(art.metrics or []), list(art.qa_pairs or []), list(art.highlights or []), labels)
            art.exec_summary = exec_obj["exec_summary"]
            meta["summary"] = {"headline": exec_obj["headline"], "so_what": exec_obj["so_what"]}
        elif step == "assemble":
            summ = meta.get("summary", {}) if isinstance(meta.get("summary"), dict) else {}
            exec_obj = {"headline": summ.get("headline", ""),
                        "exec_summary": art.exec_summary or "", "so_what": summ.get("so_what", "")}
            art.full_md = structuring.s8_assemble(
                ev_dict, exec_obj, list(art.metrics or []), list(art.sections or []),
                list(art.qa_pairs or []), list(art.highlights or []), list(art.speakers or []))

        # Keep the shipped text (full_md) consistent after any content-stage regen.
        if step not in ("structure", "assemble"):
            summ = meta.get("summary", {}) if isinstance(meta.get("summary"), dict) else {}
            exec_obj = {"headline": summ.get("headline", ""),
                        "exec_summary": art.exec_summary or "", "so_what": summ.get("so_what", "")}
            art.full_md = structuring.s8_assemble(
                ev_dict, exec_obj, list(art.metrics or []), list(art.sections or []),
                list(art.qa_pairs or []), list(art.highlights or []), list(art.speakers or []))

        meta["regenerated"] = step
        art.llm_meta = meta
        db.commit()
        return {"event_id": event_id, "status": "regenerated", "step": step, "version": art.version}


@celery_app.task(bind=True, name="workers.live_tasks.process_event")
def process_event(self, event_id: str, step: str | None = None) -> dict:
    """Post-call pipeline (DOCS 17 §5): finalize audio → resolve the transcription
    engine → transcribe → structure → write final segments + the ``live_artifacts``
    row → event ``ready``. A LOCAL (embargoed) final reserves decode slots so it
    never oversubscribes the box on top of live panes; a Gemini final reserves
    nothing (~0 local CPU). The admission slot is released in a ``finally`` so an
    error anywhere in the pipeline can never leak it.

    When ``step`` is given, ONLY that structuring stage is re-run over the existing
    final segments (the review Regenerate buttons) — no finalize/transcribe."""
    if step:
        return _regenerate_stage(event_id, step)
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
            # Auto-seed the ASR glossary (indication assets/trials + company) merged with any
            # typed vocab, so the finalize backfill/tail windows AND the whole-file fallback
            # bias toward the right pharma proper nouns even when the field was left blank.
            from app import indications as _indications
            cfg_json["vocabulary"] = _indications.live_glossary(
                db, feed_keys, ev.company, cfg_json.get("vocabulary"))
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
            res = None
            # Gemini progressive: if the during-call loop already transcribed most windows,
            # merge them + only the FINAL partial window here (fast). None ⇒ fall back.
            if cfg["engine"] == "gemini" and session_id:
                _merged = _finalize_progressive(session_id, audio_path, cfg_json, cfg["model"])
                if _merged is not None:
                    _set_progress(r, event_id, 65, "Merging live windows")
                    res = {"structured": _merged, "engine": "gemini", "model": cfg["model"], "cost_usd": 0.0,
                           "segments": [{"t0_ms": s.get("t0_ms", 0), "t1_ms": s.get("t1_ms", 0),
                                         "text": s.get("text", ""), "speaker": s.get("speaker")}
                                        for s in (_merged.get("transcript") or [])]}
            if res is None:
                with reservation:
                    res = transcription.transcribe(
                        audio_path, role="primary", event_type=event_type, embargo_at=embargo_at,
                        event_config=cfg_json, images=None, want_structured=want_structured)
            engine_used, model_used, cost = res["engine"], res["model"], res.get("cost_usd", 0.0)
            # The merged-window path reports 0.0 because the spend happened during the
            # call; reconstruct it from the audio actually sent, then meter it so admins
            # can see Live Events spend in Console → LLM Costs.
            if cost <= 0 and session_id:
                cost = _billed_cost_usd(session_id, engine_used)
            _record_live_cost(event_id, "live_transcription", model_used, cost)
            # Unify speaker labels across windows (one voice → one canonical name) BEFORE
            # the segments and Q&A are persisted — each Gemini window labels speakers
            # independently, so the same person otherwise ships under many aliases. Covers
            # both the merged-window path and the whole-file fallback (both set structured);
            # re-derive segments from the reconciled transcript so the DB rows match.
            if res.get("structured") and cfg["engine"] == "gemini":
                res["structured"] = structuring.reconcile_speakers(res["structured"])
                res["segments"] = [{"t0_ms": s.get("t0_ms", 0), "t1_ms": s.get("t1_ms", 0),
                                    "text": s.get("text", ""), "speaker": s.get("speaker")}
                                   for s in (res["structured"].get("transcript") or [])]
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
                # Idempotent re-processing. The write keys idx from 0, so on ANY re-run
                # (a manual re-process, or a future retry) it collided with the previous
                # run's rows on the (session_id, source, idx) unique constraint and the
                # whole task raised IntegrityError AFTER doing all the transcription work
                # — leaving the earlier, worse transcript in place. Clear prior final rows
                # first so the new transcript actually lands.
                from sqlalchemy import delete as _sql_delete
                db.execute(_sql_delete(LiveTranscriptSegment).where(
                    LiveTranscriptSegment.session_id == session_id,
                    LiveTranscriptSegment.source == "final"))
                db.flush()
                # Persist in strict chronological order. _merge_windows already sorts, but
                # re-sort here so idx (the render order) can never disagree with t0_ms — the
                # interleave symptom was idx order drifting from time order.
                for idx, s in enumerate(sorted(segments, key=lambda s: int(s.get("t0_ms", 0) or 0))):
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


def _dir_size_gb(path) -> float:
    total = 0
    try:
        for p in path.rglob("*"):
            if p.is_file():
                try:
                    total += p.stat().st_size
                except OSError:
                    pass
    except Exception:  # noqa: BLE001
        pass
    return total / 1024 ** 3


def _purge_minio_prefix(prefix: str) -> None:
    """Best-effort delete of a MinIO key prefix (guarded — S3Client may not expose
    a prefix delete; the local chunk GC is the real disk win, MinIO purge is a
    nice-to-have)."""
    try:
        from app.live import media
        client = media._s3()
        for name in ("delete_live_prefix", "delete_prefix", "remove_prefix"):
            fn = getattr(client, name, None)
            if callable(fn):
                fn(prefix)
                return
    except Exception:  # noqa: BLE001
        pass


@celery_app.task(bind=True, name="workers.live_tasks.live_media_janitor")
def live_media_janitor(self) -> dict:
    """Daily retention/GC for the live_media volume + MinIO (DOCS 12 §5). Consumes
    ``live_retention_days`` / ``live_max_disk_gb`` / ``live_keep_raw_audio``.

    (1) Delete the redundant local audio-chunk files of any session whose audio has
        been FINALIZED (``audio_key`` set) — chunks live only until finalize
        (04 §3). Gating on ``audio_key`` (not just status) avoids racing a
        ``process_event`` that is still concatenating chunks. This is the main disk win.
    (2) Retention purge of UNSHIPPED events older than ``live_retention_days``
        (local dir + best-effort MinIO). SHIPPED events keep their media forever
        (the feed sidecar references it).
    (3) Report live_media disk usage vs the cap (warn if exceeded)."""
    import datetime as _dt
    import shutil
    from pathlib import Path

    from sqlalchemy import select

    from app.database import SessionLocal
    from app.live import media
    from app.models.live_event import LiveEvent, LiveSession

    root = Path(settings.live_media_dir)
    freed_chunks, purged_events = 0, 0
    now = _dt.datetime.now(_dt.timezone.utc)
    retention = _dt.timedelta(days=settings.live_retention_days)

    with SessionLocal() as db:
        # (1) finalized sessions → drop their local chunk dirs
        finalized = db.execute(
            select(LiveSession).where(LiveSession.audio_key.isnot(None))
        ).scalars().all()
        for s in finalized:
            cdir = media.chunk_dir(str(s.event_id), str(s.id))
            if cdir.exists():
                try:
                    shutil.rmtree(cdir, ignore_errors=True)
                    freed_chunks += 1
                except Exception:  # noqa: BLE001
                    pass

        # (2) retention purge of old UNSHIPPED events (shipped kept indefinitely)
        old = db.execute(
            select(LiveEvent).where(
                LiveEvent.starts_at < (now - retention),
                LiveEvent.status != "shipped",
            )
        ).scalars().all()
        for ev in old:
            evdir = root / str(ev.id)
            if evdir.exists():
                shutil.rmtree(evdir, ignore_errors=True)
            _purge_minio_prefix(f"live/{ev.id}/")
            purged_events += 1

    # (3) disk-pressure report
    disk = None
    try:
        usage = shutil.disk_usage(str(root))
        used_gb = _dir_size_gb(root)
        disk = {"free_gb": round(usage.free / 1024 ** 3, 1),
                "live_used_gb": round(used_gb, 1), "max_gb": settings.live_max_disk_gb}
        if used_gb > settings.live_max_disk_gb:
            logger.warning("live_media_janitor: live usage %.1fGB exceeds cap %sGB",
                           used_gb, settings.live_max_disk_gb)
    except Exception:  # noqa: BLE001
        pass

    return {"status": "ok", "freed_chunk_dirs": freed_chunks,
            "purged_events": purged_events, "disk": disk}

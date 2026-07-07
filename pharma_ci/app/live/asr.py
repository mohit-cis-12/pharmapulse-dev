"""CI Scientists Live — local faster-whisper ASR primitive (DOCS 07 §1-3).

Powers the live-pane transcript and the offline/no-egress FALLBACK final pass.
The PRIMARY final transcript comes from Gemini whole-file (07 §0) — this is the
keyless, $0, local engine used when the resolved engine is ``faster_whisper``.

CONCURRENCY (scale rework — 4-5 simultaneous live calls): the interim live pane
runs on a THREADS-pool Celery worker, so ALL concurrent sessions share ONE
resident ``WhisperModel`` (CTranslate2 releases the GIL during decode and is
safe for concurrent ``transcribe`` up to ``num_workers``). Two invariants keep
this honest on the constrained box:

* ``_get_model`` builds under ``_BUILD_LOCK`` (double-checked) so a cold start
  with N threads builds the model ONCE, not N times (which would transiently
  need N× the RAM and OOM the box).
* ``_DECODE_GATE`` (a bounded semaphore sized ``live_max_concurrent_decodes``)
  wraps every ``model.transcribe`` call so no more than that many decodes burn
  CPU at once — and it is pinned EQUAL to the interim model's ``num_workers`` so
  "3 decode slots" means exactly 3, never an inflated advertisement.

``faster_whisper`` is imported LAZILY (inside the functions) so importing this
module never fails just because the wheel isn't installed yet.
"""
from __future__ import annotations

import contextlib
import logging
import threading

from app.config import settings

logger = logging.getLogger(__name__)

# (model, device, compute_type, cpu_threads, num_workers) -> WhisperModel.
# cpu_threads/num_workers are PART of the key so the interim model (few threads,
# many workers) and the final model (many threads, one worker) are DISTINCT warm
# singletons — otherwise the final path would silently reuse the interim model.
_MODELS: dict[tuple, object] = {}
_BUILD_LOCK = threading.Lock()

# Bounded decode gate — no more than ``live_max_concurrent_decodes`` model.transcribe
# calls burn CPU at once (protects the E/P cores from oversubscription vs the
# crawl/filter/enrich fleet). Pinned EQUAL to the interim model's num_workers.
_DECODE_GATE = threading.BoundedSemaphore(max(1, settings.live_max_concurrent_decodes))


def _key(model, device, compute_type, cpu_threads, num_workers) -> tuple:
    return (
        model or settings.live_asr_model_live,
        device or settings.live_asr_device,
        compute_type or settings.live_asr_compute_type,
        int(cpu_threads or 0),          # 0 = CTranslate2 default (all cores)
        int(num_workers or 1),
    )


def _get_model(model=None, device=None, compute_type=None, cpu_threads=None, num_workers=None):
    k = _key(model, device, compute_type, cpu_threads, num_workers)
    m = _MODELS.get(k)
    if m is not None:
        return m   # cached — no need to import faster_whisper at all
    # Double-checked build under the lock so N concurrent threads that all miss
    # the cache still construct the model exactly ONCE (no transient N× RAM).
    with _BUILD_LOCK:
        m = _MODELS.get(k)
        if m is None:
            from faster_whisper import WhisperModel  # lazy — only needed to BUILD
            logger.info(
                "faster-whisper: loading model=%s device=%s compute=%s cpu_threads=%s num_workers=%s (first run downloads)…",
                *k,
            )
            m = WhisperModel(k[0], device=k[1], compute_type=k[2], cpu_threads=k[3], num_workers=k[4])
            _MODELS[k] = m
    return m


def warm(model=None, device=None, compute_type=None, cpu_threads=None, num_workers=None) -> tuple[bool, str]:
    """Load the model (download on first call). Returns (ok, detail). A failure
    here is amber ('loading'/'unavailable'), not a crash (18 §4.2)."""
    try:
        _get_model(model, device, compute_type, cpu_threads, num_workers)
        return True, "ready"
    except Exception as exc:  # noqa: BLE001 — surfaced as amber, never fatal
        logger.warning("faster-whisper warm() failed: %s", exc)
        return False, str(exc)


def _segments_out(segments) -> list[dict]:
    out: list[dict] = []
    for s in segments:
        text = (s.text or "").strip()
        if not text:
            continue
        out.append({"t0_ms": int((s.start or 0) * 1000), "t1_ms": int((s.end or 0) * 1000), "text": text})
    return out


def transcribe_file(
    path: str,
    *,
    model=None,
    device=None,
    compute_type=None,
    cpu_threads=None,
    num_workers=None,
    initial_prompt: str = "",
    vad_filter: bool = True,
    language: str = "en",
    beam_size: int = 5,
    condition_on_previous_text: bool = True,
) -> list[dict]:
    """Transcribe an audio file (webm/opus/wav — PyAV decodes) into segments
    ``[{t0_ms, t1_ms, text}]``. ``vad_filter`` cuts at silences (silero) so words
    are never truncated at chunk-upload boundaries (07 §1.1).

    The live pane passes ``beam_size=1`` (greedy, 2.5-4× faster) and
    ``condition_on_previous_text=False`` (no cross-window repetition-loop
    hallucination); the local FINAL pass keeps beam_size=5. Every decode goes
    through ``_DECODE_GATE`` so concurrent panes never oversubscribe the CPU."""
    m = _get_model(model, device, compute_type, cpu_threads, num_workers)
    with _DECODE_GATE:
        segments, _info = m.transcribe(
            path,
            initial_prompt=initial_prompt or None,
            vad_filter=vad_filter,
            language=language,
            beam_size=beam_size,
            condition_on_previous_text=condition_on_previous_text,
            word_timestamps=False,
        )
        # Materialise INSIDE the gate — faster-whisper is a lazy generator; the
        # actual decode happens as we iterate, so releasing early would defeat
        # the concurrency bound.
        return _segments_out(segments)


def transcribe_samples(
    samples,
    *,
    model=None,
    device=None,
    compute_type=None,
    cpu_threads=None,
    num_workers=None,
    initial_prompt: str = "",
    vad_filter: bool = True,
    language: str = "en",
    beam_size: int = 1,
    condition_on_previous_text: bool = False,
) -> list[dict]:
    """Incremental path: transcribe a pre-decoded float32 mono@16k numpy array
    (a delta window) instead of a file. Same gate/segments contract as
    ``transcribe_file``. Used only when ``live_incremental_transcription`` is on."""
    m = _get_model(model, device, compute_type, cpu_threads, num_workers)
    with _DECODE_GATE:
        segments, _info = m.transcribe(
            samples,
            initial_prompt=initial_prompt or None,
            vad_filter=vad_filter,
            language=language,
            beam_size=beam_size,
            condition_on_previous_text=condition_on_previous_text,
            word_timestamps=False,
        )
        return _segments_out(segments)


@contextlib.contextmanager
def reserve_decode_slots(n: int):
    """Cross-lane advisory reservation: an embargoed/congress LOCAL final pass
    (on the separate live_final worker process) publishes a Redis flag that the
    interim loop reads to back off, so a long local final degrades the interim
    panes gracefully (bigger lag) instead of oversubscribing the box on top of
    them. Best-effort: if Redis is down this is a no-op and the box relies on the
    per-process gate + mem_limits. NOT a true distributed semaphore — the common
    critical case (5 panes, ONE interim process) is fully covered by _DECODE_GATE;
    this only softens the rare embargoed-final-during-live coincidence."""
    r = None
    try:
        import redis

        r = redis.from_url(settings.redis_url, socket_timeout=2, socket_connect_timeout=2)
        r.set("live:decode_reserved", int(n), ex=settings.live_lock_ttl_s)
    except Exception as exc:  # noqa: BLE001
        logger.debug("reserve_decode_slots(%s): no redis (%s)", n, exc)
        r = None
    try:
        yield
    finally:
        if r is not None:
            with contextlib.suppress(Exception):
                r.delete("live:decode_reserved")


def decode_reserved() -> int:
    """How many decode slots a concurrent local final has reserved (0 if none /
    no Redis). Read once per cycle by the interim loop to decide back-off."""
    try:
        import redis

        v = redis.from_url(settings.redis_url, socket_timeout=2, socket_connect_timeout=2).get("live:decode_reserved")
        return int(v) if v else 0
    except Exception:  # noqa: BLE001
        return 0

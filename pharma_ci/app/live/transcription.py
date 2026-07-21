"""CI Scientists Live — AUDIO transcription engine registry + resolver (DOCS 17 §4-6).

Audio-to-model is a distinct modality (Gemini files+multimodal, OpenAI/Groq
`audio.transcriptions`, local faster-whisper) with different SDK shapes, so it lives
HERE and is NEVER routed through ``app/llm.py`` (18 §8). All heavy SDKs are imported
LAZILY inside the engine methods, so this module imports cleanly regardless of what
is installed.

Resolution precedence (``resolve_transcription_engine``), highest first:
1. Auto-force-local (compliance) — ``event_type=='medical_congress'`` OR
   ``embargo_at`` set OR offline → ``faster_whisper``; if a local engine can't run,
   the chain HARD-FAILS rather than degrading upward to cloud (audio never egresses
   on a congress/embargo event).
2. Explicit per-event override ``event_config['asr_engine']``.
3. The ``transcription_configs`` row for the role (the Settings-UI global default).
4. Env defaults from ``app.config``.
"""
from __future__ import annotations

import logging
import os
import re
import socket
import time
from typing import Protocol, TypedDict

from app.config import settings
from app.crypto import decrypt_secret
from app.live.engines import (
    COST_RATES_USD_PER_HR,
    ENGINE_DEFAULT_MODEL,
    ENGINE_MATRIX,
    TERMINAL_FALLBACK_ENGINE,
)

logger = logging.getLogger(__name__)


class Segment(TypedDict):
    t0_ms: int
    t1_ms: int
    text: str
    speaker: str | None


class TranscriptionResult(TypedDict):
    segments: list[Segment]
    structured: dict | None      # non-None ONLY for the Gemini engine (transcript+structure)
    engine: str
    model: str
    tokens_used: int
    cost_usd: float
    duration_s: float


# ── LIVE_ARTIFACT_SCHEMA — the authoritative artifact contract (17 §6) ───────
# Canonical time = t_ms (integer ms). The Gemini structured output AND the local
# S1-S9 output must both produce exactly this shape. Kept as a plain JSON-schema
# dict (google-genai accepts a dict for response_schema) so importing this module
# never needs the genai types.
LIVE_ARTIFACT_SCHEMA: dict = {
    "type": "object",
    "properties": {
        "transcript": {"type": "array", "items": {"type": "object", "properties": {
            "t0_ms": {"type": "integer"}, "t1_ms": {"type": "integer"},
            "text": {"type": "string"}, "speaker": {"type": "string"}}}},
        "sections": {"type": "array", "items": {"type": "object", "properties": {
            "id": {"type": "string"}, "title": {"type": "string"},
            "kind": {"type": "string", "enum": ["operator", "prepared", "qa"]},
            "t0_ms": {"type": "integer"}, "t1_ms": {"type": "integer"},
            "body_md": {"type": "string"}, "slide_ids": {"type": "array", "items": {"type": "string"}}}}},
        "qa_pairs": {"type": "array", "items": {"type": "object", "properties": {
            "idx": {"type": "integer"}, "asker": {"type": "string"}, "asker_firm": {"type": "string"},
            "question": {"type": "string"}, "answerer": {"type": "string"}, "answer": {"type": "string"},
            "verbatim_quote": {"type": "string"}, "topics": {"type": "array", "items": {"type": "string"}},
            "assets": {"type": "array", "items": {"type": "string"}}, "t0_ms": {"type": "integer"}}}},
        "metrics": {"type": "array", "items": {"type": "object", "properties": {
            "label": {"type": "string"}, "value": {"type": "string"}, "period": {"type": "string"},
            "comparison": {"type": "string"},
            "kind": {"type": "string", "enum": ["revenue", "guidance", "margin", "pipeline_milestone", "regulatory", "other"]},
            "quote": {"type": "string"}, "t_ms": {"type": "integer"}}}},
        "highlights": {"type": "array", "items": {"type": "object", "properties": {
            "feed_key": {"type": "string"}, "text": {"type": "string"}, "why": {"type": "string"},
            "asset": {"type": "string"}, "t_ms": {"type": "integer"}, "weight": {"type": "integer"}}}},
        "speakers": {"type": "array", "items": {"type": "object", "properties": {
            "name": {"type": "string"},
            "role": {"type": "string", "enum": ["exec", "analyst", "operator"]}, "org": {"type": "string"}}}},
        "exec_summary": {"type": "string"},
    },
}


# ── online check (cached, short timeout; false-negative only downgrades to local) ─
_online_cache = {"ts": 0.0, "ok": True}


def _is_online(timeout: float = 1.5, ttl: float = 30.0) -> bool:
    now = time.time()
    if now - _online_cache["ts"] < ttl:
        return _online_cache["ok"]
    ok = False
    for host, port in (("1.1.1.1", 53), ("8.8.8.8", 53)):
        try:
            with socket.create_connection((host, port), timeout=timeout):
                ok = True
                break
        except OSError:
            continue
    _online_cache["ts"] = now
    _online_cache["ok"] = ok
    return ok


# ── key resolution (mirrors ai_config env fallback) ─────────────────────────
def _effective_transcription_key(engine: str, configured: str | None) -> str:
    if configured:
        return configured
    if engine == "gemini":
        return settings.gemini_api_key or ""
    if engine == "openai":
        return settings.openai_api_key or ""
    if engine == "groq":
        return settings.groq_api_key or ""
    return ""  # faster_whisper is keyless/local


def _transcription_defaults(role: str) -> dict:
    """Env-seeded default when no transcription_configs row exists."""
    if role == "live":
        # Horizontal-scale lever: for a NON-force-local session (force-local is
        # already handled ahead of this in the resolver), prefer fast cloud STT
        # for the interim pane when a key exists, so the pane offloads the box and
        # concurrency scales past the ~4-5 local-decode ceiling. faster_whisper is
        # the fallback (and the ONLY engine on the force-local path).
        if settings.live_interim_prefer_cloud:
            eng = (settings.live_interim_cloud_engine or "groq").strip().lower()
            if eng in ENGINE_MATRIX["live"] and _effective_transcription_key(eng, None):
                return {"engine": eng, "model": ENGINE_DEFAULT_MODEL.get(eng, ""),
                        "api_key": "", "endpoint": "", "fallback_engine": "faster_whisper", "params": {}}
        return {"engine": "faster_whisper", "model": settings.live_interim_asr_model,
                "api_key": "", "endpoint": "", "fallback_engine": None, "params": {}}
    # primary
    engine = (settings.live_asr_engine or "gemini").strip().lower()
    return {"engine": engine, "model": ENGINE_DEFAULT_MODEL.get(engine, "gemini-flash-latest"),
            "api_key": "", "endpoint": "", "fallback_engine": None, "params": {}}


def _row_for_role(db, role: str):
    from app.models.transcription_config import TranscriptionConfig
    return db.get(TranscriptionConfig, role)


def resolve_transcription_engine(
    role: str,
    *,
    event_type: str | None = None,
    embargo_at=None,
    event_config: dict | None = None,
    db=None,
) -> dict:
    """Resolve the active engine config for ``role`` ('primary' | 'live').
    Returns ``{engine, model, api_key, endpoint, fallback_engine, params, forced_local}``."""
    event_config = event_config or {}
    valid = set(ENGINE_MATRIX.get(role, ENGINE_MATRIX["primary"]))

    # Gemini-only mode (user directive): every role resolves to Gemini — no force-
    # local, no DB/override to another engine, no local fallback.
    if settings.live_gemini_only:
        # MODEL SPLIT: the in-call pane ('live') stays on the flash tier for latency; the
        # post-call 'primary' pass — the transcript that actually ships — uses the pro
        # tier, because dense pharma terminology is exactly where flash degrades.
        model = ENGINE_DEFAULT_MODEL["gemini"]
        if role == "primary" and (settings.live_gemini_final_model or "").strip():
            model = settings.live_gemini_final_model.strip()
        # Honour a key saved in Transcription Settings. This branch used to return
        # api_key="" unconditionally, so build_engine fell through to the env
        # GEMINI_API_KEY and a key pasted into the UI had NO effect on Live Events —
        # which matters when the env key's project is rate-limited and you need to swap
        # to another one without a redeploy.
        api_key = ""
        try:
            close_k = False
            if db is None:
                from app.database import SessionLocal
                _db, close_k = SessionLocal(), True
            else:
                _db = db
            try:
                row = _row_for_role(_db, role)
                api_key = decrypt_secret((getattr(row, "api_key", None) or "").strip())
            finally:
                if close_k:
                    _db.close()
        except Exception as exc:  # noqa: BLE001 — never block transcription on a key lookup
            logger.debug("resolve_transcription_engine(%s): DB key lookup failed (%s)", role, exc)
        return {"engine": "gemini", "model": model,
                "api_key": api_key, "endpoint": "", "fallback_engine": None,
                "params": {}, "forced_local": False}

    force_local = (
        event_type == "medical_congress"
        or embargo_at is not None
        or not _is_online()
    )
    if force_local:
        return {"engine": TERMINAL_FALLBACK_ENGINE,
                "model": settings.live_asr_model_final if role == "primary" else settings.live_asr_model_live,
                "api_key": "", "endpoint": "", "fallback_engine": None, "params": {}, "forced_local": True}

    # 2. explicit per-event override
    override = (event_config.get("asr_engine") or "").strip().lower()
    if override and override in valid:
        return {"engine": override, "model": ENGINE_DEFAULT_MODEL.get(override, ""),
                "api_key": "", "endpoint": "", "fallback_engine": None, "params": {}, "forced_local": False}

    # 3. DB row (Settings-UI global default) — own session if none passed
    close = False
    if db is None:
        from app.database import SessionLocal
        db = SessionLocal()
        close = True
    try:
        row = _row_for_role(db, role)
    finally:
        if close:
            db.close()
    if row is not None and (row.engine or "").strip().lower() in valid:
        return {"engine": row.engine.strip().lower(),
                "model": (row.model or ENGINE_DEFAULT_MODEL.get(row.engine, "")).strip(),
                # Decrypt choke point for the transcription_configs key — mirrors
                # app/llm.py::resolve_profile. build_engine()/_effective_transcription_key
                # consume this transitively, so decrypting once here is enough. Written
                # encrypted by app/api/transcription_settings.py; legacy plaintext rows
                # pass through unchanged (app.crypto.decrypt_secret).
                "api_key": decrypt_secret((row.api_key or "").strip()),
                "endpoint": (row.endpoint or "").strip(),
                "fallback_engine": (row.fallback_engine or None),
                "params": dict(row.params or {}), "forced_local": False}

    # 4. env default
    d = _transcription_defaults(role)
    d["forced_local"] = False
    return d


def _fallback_chain(resolved: dict) -> list[str]:
    """Ordered, de-duped engines to try. A force-local resolution is local-ONLY
    (no cloud). Otherwise the terminal local engine is always appended."""
    if resolved.get("forced_local"):
        return [TERMINAL_FALLBACK_ENGINE]
    chain = [resolved["engine"]]
    if resolved.get("fallback_engine"):
        chain.append(resolved["fallback_engine"])
    # Gemini-only mode drops the local terminal fallback (no faster-whisper anywhere).
    if not settings.live_gemini_only:
        chain.append(TERMINAL_FALLBACK_ENGINE)
    seen: set[str] = set()
    return [e for e in chain if not (e in seen or seen.add(e))]


# ── engines (lazy SDK imports; §4.3) ────────────────────────────────────────
class TranscriptionEngine(Protocol):
    name: str
    def is_available(self) -> tuple[bool, str]: ...
    def warm(self) -> None: ...
    def transcribe_file(self, audio_path: str, *, prompt: str = "", images: list[str] | None = None,
                        want_structured: bool = False) -> TranscriptionResult: ...


class FasterWhisperEngine:
    name = "faster_whisper"

    def __init__(self, cfg: dict):
        self.cfg = cfg

    def is_available(self) -> tuple[bool, str]:
        import importlib.util
        return (importlib.util.find_spec("faster_whisper") is not None,
                "faster-whisper not installed" if importlib.util.find_spec("faster_whisper") is None else "ready")

    def warm(self) -> None:
        from app.live import asr
        asr.warm(model=self.cfg.get("model"))

    def transcribe_file(self, audio_path, *, prompt="", images=None, want_structured=False) -> TranscriptionResult:
        from app.live import asr
        t0 = time.time()
        # The local final/fallback pass gets its OWN model key (more threads, one
        # worker) so it never collides with the interim (base.en/2-thread) model in
        # the shared cache and blows the interim worker's mem_limit.
        segs = asr.transcribe_file(
            audio_path, model=self.cfg.get("model") or settings.live_asr_model_final,
            initial_prompt=prompt, cpu_threads=settings.live_final_cpu_threads, num_workers=1)
        return {"segments": [{"t0_ms": s["t0_ms"], "t1_ms": s["t1_ms"], "text": s["text"], "speaker": None} for s in segs],
                "structured": None, "engine": self.name, "model": self.cfg.get("model") or settings.live_asr_model_final,
                "tokens_used": 0, "cost_usd": 0.0, "duration_s": round(time.time() - t0, 2)}


class _OpenAICompatWhisper:
    """Shared impl for OpenAI + Groq (same `openai` SDK, different base_url/key)."""
    name = "openai"

    def __init__(self, cfg: dict, *, base_url: str | None = None, api_key: str | None = None, default_model="whisper-1"):
        self.cfg = cfg
        self._base_url = base_url
        self._api_key = api_key
        self._default_model = default_model

    def is_available(self) -> tuple[bool, str]:
        return (bool(self._api_key), "ready" if self._api_key else "no API key")

    def warm(self) -> None:
        return None

    def transcribe_file(self, audio_path, *, prompt="", images=None, want_structured=False) -> TranscriptionResult:
        from openai import OpenAI
        client = OpenAI(api_key=self._api_key, base_url=self._base_url) if self._base_url else OpenAI(api_key=self._api_key)
        t0 = time.time()
        with open(audio_path, "rb") as fh:
            resp = client.audio.transcriptions.create(
                model=self.cfg.get("model") or self._default_model, file=fh,
                prompt=prompt or None, response_format="verbose_json", timestamp_granularities=["segment"],
            )
        segs = []
        for s in getattr(resp, "segments", None) or []:
            segs.append({"t0_ms": int(getattr(s, "start", 0) * 1000), "t1_ms": int(getattr(s, "end", 0) * 1000),
                         "text": (getattr(s, "text", "") or "").strip(), "speaker": None})
        if not segs and getattr(resp, "text", None):
            segs = [{"t0_ms": 0, "t1_ms": 0, "text": resp.text.strip(), "speaker": None}]
        return {"segments": segs, "structured": None, "engine": self.name,
                "model": self.cfg.get("model") or self._default_model,
                "tokens_used": 0, "cost_usd": 0.0, "duration_s": round(time.time() - t0, 2)}


class GroqWhisperEngine(_OpenAICompatWhisper):
    name = "groq"


# Q&A cleanup policy. Shared verbatim with app/live/structuring.py::s4_qa so the Gemini
# one-call path and the DeepSeek regen path produce the SAME style — otherwise clicking
# "Regenerate → qa" visibly rewrites the Q&A the analyst already reviewed.
QA_SANITIZATION = (
    "For qa_pairs ONLY (never the transcript), write clean readable prose: remove filler "
    "words (uh, um, er, you know, I mean, sort of), false starts, stammers, self-"
    "corrections and verbatim repetitions. This is DISFLUENCY REMOVAL, NOT summarising: "
    "keep the full substance, meaning, intent, hedging and tone of every question and "
    "answer; keep every number, percentage, currency, date, drug name, trial name and "
    "guidance figure EXACTLY as spoken; never merge distinct questions, never reorder "
    "them, never drop a question, and never add anything that was not said. If removing a "
    "filler would change the meaning, keep it."
)

# Default multimodal prompt for Gemini transcription + structuring.
#
# THE TRAP THIS PROMPT EXISTS TO AVOID. It previously said "(correct obvious mis-hearings)"
# and scoped "verbatim" to figures and asset names only — which told the model it was free
# to rewrite everything else, so the transcript came back as tidied prose rather than what
# was actually said. The transcript and the Q&A need OPPOSITE policies, and the prompt has
# to say so explicitly or the model applies one policy to both.
_GEMINI_PROMPT = (
    "Transcribe and structure this pharmaceutical earnings/investor call.\n\n"
    "TRANSCRIPT — STRICTLY VERBATIM. The `transcript` array must be a word-for-word record "
    "of what was actually said, including filler words (uh, um), false starts, stammers, "
    "repetitions and incomplete sentences. Do NOT clean it up, do NOT paraphrase, do NOT "
    "summarise, do NOT drop asides or small talk, and do NOT skip any speech. Transcribe "
    "the ENTIRE audio from start to finish. The ONLY correction permitted is to spell "
    "pharmaceutical proper nouns correctly — drug brand names, INN/generic names, "
    "mechanisms of action, trial names/acronyms, gene/target symbols, dosages and "
    "regulatory terms — which must appear EXACTLY as intended. Every financial figure and "
    "named asset must be verbatim.\n\n"
    + QA_SANITIZATION +
    "\n\nverbatim_quote must be an EXACT substring of the transcript — it is the audit "
    "trail an analyst uses to verify a cleaned-up answer, so it is never sanitized.\n\n"
    "Never invent facts, numbers or names that were not spoken."
)


def prompt_with_vocab(vocabulary: str | None) -> str:
    """Augment the Gemini prompt with the per-event 'terms to watch for' glossary so
    unusual pharma-asset pronunciations are transcribed correctly. Empty vocabulary
    returns '' → the engine falls back to the default prompt."""
    v = (vocabulary or "").strip()
    if not v:
        return ""
    return (_GEMINI_PROMPT + "\n\nEXPECTED TERMS — the following names/terms are likely spoken in this "
            "audio; transcribe each EXACTLY as written even if pronounced unusually or non-natively, "
            "and NEVER substitute a similar-sounding common word for one of them:\n" + v)


def _ffmpeg_available() -> bool:
    import shutil
    return bool(shutil.which("ffmpeg") and shutil.which("ffprobe"))


def _audio_duration_s(path: str) -> float:
    """Audio duration in seconds. Returns 0.0 only when the file is genuinely unreadable.

    THE TRAP THIS FUNCTION EXISTS TO CLOSE. The container-header probe
    (``ffprobe -show_entries format=duration``) prints ``N/A`` for a WebM written in
    STREAMING mode — which is exactly what the browser's MediaRecorder produces, and
    therefore what every in-call chunk concatenation is. ``float("N/A")`` raises, and
    the old bare ``except`` swallowed it and returned 0.0. That single silent zero
    killed the live pane for an entire 36-minute production call: the progressive loop
    gates on ``duration_s > 0`` so no window ever fired, while the post-call path's
    ``duration > threshold`` check also went false and quietly fell back to a single
    whole-file call (which works, hence "the final succeeded but live showed nothing").

    So: try the cheap header probe first (correct for finalized/seekable files), and
    when it yields nothing usable, DECODE the stream to measure it for real. ffmpeg
    decodes headerless WebM fine — it just has to read the whole thing. Never return a
    silent zero: every fallback and every failure is logged.
    """
    import subprocess

    # 1. Fast path — container header. Correct whenever the file was written seekably.
    try:
        out = subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration",
             "-of", "default=noprint_wrappers=1:nokey=1", path],
            capture_output=True, text=True, timeout=60)
        raw = (out.stdout or "").strip()
        val = float(raw)
        if val > 0:
            return val
    except (ValueError, TypeError):
        # "N/A"/"" → streaming-mode container with no Duration element. Expected for
        # MediaRecorder output; fall through to the decode probe.
        pass
    except Exception as exc:  # noqa: BLE001
        logger.warning("_audio_duration_s: ffprobe failed on %s (%s)", path, exc)

    # 2. Decode probe — authoritative for headerless/streaming containers. Decodes the
    #    stream and reports the final output timestamp.
    #    `-progress pipe:1` emits machine-readable `out_time_us=` lines on STDOUT. Do not
    #    switch this to scraping the human `time=` stats off stderr: those are info-level
    #    and `-v error` silences them, which yields a false 0.0 — the very failure mode
    #    this function exists to prevent.
    try:
        out = subprocess.run(
            ["ffmpeg", "-v", "error", "-progress", "pipe:1", "-i", path, "-f", "null", "-"],
            capture_output=True, text=True, timeout=1800)
        us = re.findall(r"^out_time_us=(\d+)$", out.stdout or "", re.MULTILINE)
        if us:
            val = int(us[-1]) / 1_000_000.0
            if val > 0:
                logger.debug("_audio_duration_s: header had no duration; decoded %.1fs from %s", val, path)
                return val
    except Exception as exc:  # noqa: BLE001
        logger.warning("_audio_duration_s: decode probe failed on %s (%s)", path, exc)

    logger.warning("_audio_duration_s: could not determine duration of %s — returning 0.0", path)
    return 0.0


def _cut_audio_window(path: str, t0: float, t1: float) -> str:
    """Cut [t0, t1] of the audio into a fresh temp 16 kHz mono WAV via ffmpeg input-seek.
    WAV (not .webm/opus) because Gemini's Files API infers video/webm from the extension
    and rejects an audio-only webm as a failed video; audio/wav is always processed. 16 kHz
    mono is the standard ASR rate and keeps each window's upload small."""
    import subprocess
    import tempfile
    fd, out = tempfile.mkstemp(suffix=".wav")
    os.close(fd)
    subprocess.run(
        ["ffmpeg", "-v", "error", "-y", "-ss", f"{t0:.3f}", "-i", path,
         "-t", f"{max(0.1, t1 - t0):.3f}", "-vn", "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", out],
        check=True, timeout=600)
    return out


_GEMINI_SAFE_AUDIO = (".wav", ".mp3", ".flac", ".m4a", ".aac", ".ogg", ".aiff", ".aif")


def _transcode_to_wav(path: str) -> str:
    """Whole-file transcode to 16 kHz mono WAV so a single Gemini upload is a format
    the Files API always processes (the assembled call audio is .webm/opus, which
    Gemini mis-detects as video and fails). Caller unlinks the returned temp file."""
    import subprocess
    import tempfile
    fd, out = tempfile.mkstemp(suffix=".wav")
    os.close(fd)
    subprocess.run(
        ["ffmpeg", "-v", "error", "-y", "-i", path, "-vn", "-ac", "1", "-ar", "16000",
         "-c:a", "pcm_s16le", out],
        check=True, timeout=1200)
    return out


def _wait_files_active(client, files, *, timeout_s: float = 180.0, poll_s: float = 1.0) -> None:
    """Gemini Files API: an uploaded audio/video file is PROCESSING before it may be
    used in generate_content — using it too early is a 400 FAILED_PRECONDITION
    ("not in an ACTIVE state"). Poll each file until ACTIVE (raise on FAILED/timeout).
    Larger opus windows take a few seconds to become ACTIVE, so this is load-bearing."""
    deadline = time.time() + timeout_s
    for f in files:
        name = getattr(f, "name", None)
        if not name:
            continue
        while True:
            state = getattr(client.files.get(name=name), "state", None)
            state_name = (getattr(state, "name", None) or str(state or "")).upper()
            if state_name == "ACTIVE":
                break
            if state_name == "FAILED":
                raise RuntimeError(f"Gemini file {name} processing FAILED")
            if time.time() > deadline:
                raise TimeoutError(f"Gemini file {name} not ACTIVE after {timeout_s:.0f}s (state={state_name})")
            time.sleep(poll_s)


def _normalize_window_ts(segs: list, window_ms: int) -> list:
    """Coerce ONE window's per-segment timestamps into a sane, monotonic [0, window_ms]
    local range before the caller offsets them to absolute call time.

    THE BUG THIS EXISTS TO FIX (2026-07-21): Gemini's transcript timestamps are wildly
    inconsistent in SCALE across windows on the same call — observed on real audio, all
    for 300s windows:
      * window @1620s → t0_ms 0..295   (SECONDS mislabelled as ms; ×1000 gives 0..295s)
      * window @1890s → t0_ms 0..447500 (ms, but extrapolated 147s PAST the window)
      * window @2160s → t0_ms 0..355000 (ms, extrapolated past the window)
    Offset raw, the first collapses 55 segments into 0.3s and the others scatter past
    their neighbour — which on a real 72-min call left a 13-MINUTE hole in the merged
    transcript even though every window transcribed perfectly. The per-segment ORDER
    Gemini returns IS reliable; only the numbers aren't. So: detect the scale, clamp into
    the window, and when the values are degenerate (everything at ~0, or scattered far
    past the end) fall back to an even by-order distribution so the text stays gap-free
    and monotonic.
    """
    if not segs:
        return segs
    n = len(segs)
    t0s = [int(s.get("t0_ms", 0) or 0) for s in segs]
    mx = max(t0s)
    win_s = max(1, window_ms // 1000)
    # A whole window whose timestamps never exceed ~1.5x the window length *in seconds*
    # is the model emitting seconds — rescale to ms.
    scale = 1000.0 if 0 < mx <= win_s * 1.5 else 1.0
    scaled = [int(t * scale) for t in t0s]
    span = (max(scaled) - min(scaled)) if scaled else 0
    distinct = len(set(scaled))
    # THE COLLAPSE BUG (2026-07-21): Gemini frequently returns a whole window's segments
    # with the SAME (or near-same) t0_ms — 13-15 sequential sentences all stamped at one
    # value, zero-width. The previous "degenerate" test missed this whenever a couple of
    # outliers stretched `span` past 20% of the window, so the else-branch copied the
    # collapsed values verbatim and a stable t0-only sort then block-interleaved them.
    # Raw numbers are trustworthy ONLY when they are spread AND mostly distinct AND stay
    # inside the window; the segment ORDER is always reliable. Otherwise place segments
    # evenly by order so the output is guaranteed monotonic and readable.
    healthy = (span >= window_ms * 0.3
               and distinct >= max(2, int(n * 0.6))
               and max(scaled) <= window_ms * 1.3)
    # Gemini routinely extrapolates a little PAST the window end (up to the 1.3x the
    # health check tolerates). Clamping those to window_ms piles every overflow segment
    # onto the ceiling — observed after the first fix as 8 tail segments tied at one
    # timestamp. Compress proportionally instead, so order and relative spacing survive
    # and nothing collides at the end.
    mxs = max(scaled) if scaled else 0
    squeeze = (window_ms / mxs) if (healthy and mxs > window_ms) else 1.0
    # Per-segment floor: no two segments may share a t0, and t1 is always > t0. Even
    # division of the window guarantees strict monotonicity even for a fully-collapsed
    # input (the 32:00 / 36:30 clusters).
    min_gap = max(1, window_ms // (n + 1))
    out = []
    prev = -min_gap
    for i, s in enumerate(segs):
        if healthy:
            t0 = max(0, min(int(scaled[i] * squeeze), window_ms))
        else:
            t0 = int((i + 1) * window_ms / (n + 1))     # 1/(n+1) … n/(n+1) of the window
        if t0 <= prev:                                  # kill ties / out-of-order → strict increase
            t0 = min(prev + min_gap, window_ms)
        prev = t0
        raw_t1 = int((s.get("t1_ms", 0) or 0) * scale * squeeze) if healthy else 0
        t1 = min(raw_t1, window_ms) if raw_t1 > t0 else min(t0 + min_gap, window_ms)
        if t1 <= t0:
            t1 = t0 + 1
        out.append({**s, "t0_ms": t0, "t1_ms": t1})
    return out


def _merge_windows(parts: list) -> dict | None:
    """Merge per-window structured outputs: offset each window's timestamps by its
    absolute start, concatenate, and dedup at the overlap seams. exec_summary is left
    blank — the caller's S7 recomputes it over the merged whole (17 §5)."""
    if not parts:
        return None
    out: dict = {"transcript": [], "sections": [], "qa_pairs": [], "metrics": [],
                 "highlights": [], "speakers": [], "exec_summary": ""}
    # Shared by the transcript and Q&A seam dedup below.
    overlap_ms = max(1500, int(max(0, settings.live_gemini_overlap_s) * 1000))
    window_ms = max(1, int(settings.live_gemini_window_s) * 1000)

    def _norm(t: str) -> str:
        return re.sub(r"[^a-z0-9 ]+", "", (t or "").lower()).strip()[:60]

    seen_metric: set = set()
    seen_hl: set = set()
    seen_spk: set = set()
    for offset_ms, st in parts:
        # Normalise this window's unreliable per-segment timestamps into [0, window_ms]
        # BEFORE offsetting to absolute time — see _normalize_window_ts.
        for seg in _normalize_window_ts(list(st.get("transcript") or []), window_ms):
            out["transcript"].append({**seg, "t0_ms": int(seg.get("t0_ms", 0)) + offset_ms,
                                      "t1_ms": int(seg.get("t1_ms", 0)) + offset_ms})
        for sec in st.get("sections") or []:
            out["sections"].append({**sec, "t0_ms": int(sec.get("t0_ms", 0)) + offset_ms,
                                    "t1_ms": int(sec.get("t1_ms", 0)) + offset_ms})
        for q in st.get("qa_pairs") or []:
            # Dedup on normalised question OR (same asker at the same moment). Keying on
            # question text alone breaks now that Q&A is sanitized: two windows seeing the
            # same exchange word it slightly differently, so the same question would land
            # twice on every seam.
            t0 = int(q.get("t0_ms", 0)) + offset_ms
            qn, an = _norm(q.get("question", "")), _norm(q.get("asker", ""))
            if any(
                (qn and qn == _norm(p.get("question", "")))
                or (an and an == _norm(p.get("asker", "")) and abs(t0 - int(p.get("t0_ms", 0))) <= overlap_ms)
                for p in out["qa_pairs"]
            ):
                continue
            out["qa_pairs"].append({**q, "t0_ms": t0})
        for m in st.get("metrics") or []:
            key = ((m.get("label") or "").strip().lower(), str(m.get("value") or "").strip().lower())
            if key in seen_metric:
                continue
            seen_metric.add(key)
            out["metrics"].append({**m, "t_ms": int(m.get("t_ms", 0)) + offset_ms})
        for h in st.get("highlights") or []:
            key = (h.get("feed_key") or "", (h.get("text") or "").strip().lower()[:40])
            if key in seen_hl:
                continue
            seen_hl.add(key)
            out["highlights"].append({**h, "t_ms": int(h.get("t_ms", 0)) + offset_ms})
        for s in st.get("speakers") or []:
            key = (s.get("name") or "").strip().lower()
            if not key or key in seen_spk:
                continue
            seen_spk.add(key)
            out["speakers"].append(s)
    # transcript: sort by time + drop the duplicates the overlap seams produce.
    #
    # The previous rule required BOTH t0 within 1500 ms AND a byte-identical first 40
    # chars, comparing only against the immediately preceding segment. Both halves failed
    # in practice: Gemini's in-window timestamps drift (documented in live_tasks.py), so
    # the same sentence seen by two adjacent windows lands >1.5s apart and was NOT
    # deduped — ~30s of duplicated speech per seam. And a byte comparison misses when the
    # two windows chop the sentence at different words or punctuate it differently.
    #
    # Now: normalise the text (case/punctuation/whitespace) so wording differences don't
    # defeat it, widen the time tolerance to the overlap length, and compare against a
    # short lookback rather than only the last segment. Requiring BOTH a time-proximity
    # AND a normalised-text match still keeps genuinely repeated phrasing ("Thank you.
    # Next question…") that is far apart in time.
    out["transcript"].sort(key=lambda s: s.get("t0_ms", 0))
    # SAFETY NET ONLY. With live_gemini_overlap_s=0 the windows no longer double-cover any
    # audio, so there is normally nothing to dedup here. This still catches a residual near
    # duplicate (e.g. an in-call window and a finalize backfill both touching one position):
    # require BOTH an exact normalised-text match AND time proximity, so genuinely repeated
    # short lines ("Thank you." / "Next question.") far apart in time are kept. Tolerance is
    # floored at 4s (independent of the now-zero overlap) with a slightly wider lookback.
    dedup_ms = max(overlap_ms, 4000)
    deduped: list = []
    for seg in out["transcript"]:
        n = _norm(seg.get("text", ""))
        if n and any(
            abs(seg["t0_ms"] - prev["t0_ms"]) <= dedup_ms and _norm(prev.get("text", "")) == n
            for prev in deduped[-12:]
        ):
            continue
        deduped.append(seg)
    out["transcript"] = deduped
    out["sections"].sort(key=lambda s: s.get("t0_ms", 0))
    for i, q in enumerate(out["qa_pairs"]):
        q["idx"] = i
    return out


class GeminiEngine:
    name = "gemini"

    def __init__(self, cfg: dict, *, api_key: str | None = None):
        self.cfg = cfg
        self._api_key = api_key

    def is_available(self) -> tuple[bool, str]:
        return (bool(self._api_key), "ready" if self._api_key else "no API key")

    def warm(self) -> None:
        return None

    def _max_output_tokens(self) -> int:
        params = self.cfg.get("params") if isinstance(self.cfg.get("params"), dict) else {}
        return int(params.get("max_output_tokens") or settings.live_gemini_max_output_tokens)

    def _gen_one(self, client, audio_path: str, *, prompt: str, images, want_structured: bool) -> dict | None:
        """One multimodal Gemini call over one audio file (+ optional slide images)."""
        from google.genai import types
        uploaded = client.files.upload(file=audio_path)
        parts = [uploaded]
        for img in images or []:
            parts.append(client.files.upload(file=img))
        _wait_files_active(client, parts)  # audio/video must reach ACTIVE before use
        cfg_kwargs = {
            "response_mime_type": "application/json",
            "max_output_tokens": self._max_output_tokens(),
            # Transcription is a near-deterministic task. The default (1.0) gave the model
            # maximum latitude to paraphrase, which is the opposite of what a verbatim
            # record needs.
            "temperature": 0.0,
            # Bound "thinking" tokens SEPARATELY from output tokens. With no thinking_config
            # at all, reasoning drew from the SAME budget as the JSON output — on a
            # confusing stretch of audio the model could spend the entire max_output_tokens
            # ceiling thinking, then get cut off before writing any output (the 2026-07-21
            # incident: 7-17 minutes per call, repeated MAX_TOKENS truncation). Verified
            # against the real API: gemini-pro-latest REJECTS budget=0 ("this model only
            # works in thinking mode"), so this is a bounded budget, not a disable switch.
            "thinking_config": types.ThinkingConfig(thinking_budget=settings.live_gemini_thinking_budget),
        }
        if want_structured:
            cfg_kwargs["response_schema"] = LIVE_ARTIFACT_SCHEMA
        resp = client.models.generate_content(
            model=self.cfg.get("model") or "gemini-flash-latest",
            contents=[prompt or _GEMINI_PROMPT, *parts],
            config=types.GenerateContentConfig(**cfg_kwargs))
        # A MAX_TOKENS finish truncates the JSON, which _parse_gemini_json then reports as
        # an unparseable reply — indistinguishable from a model failure. Name it, so a
        # truncated window shows up as a token-budget problem instead of a mystery.
        try:
            fr = str(getattr((resp.candidates or [None])[0], "finish_reason", "") or "")
            if "MAX_TOKENS" in fr.upper():
                logger.warning("Gemini hit MAX_TOKENS (%s) — window output truncated; "
                               "raise live_gemini_max_output_tokens or shorten the window", fr)
        except Exception:  # noqa: BLE001 — diagnostics only
            pass
        return _parse_gemini_json(resp.text)

    def transcribe_window(self, audio_path: str, *, prompt: str = "") -> dict | None:
        """Transcribe + structure ONE pre-cut audio window (used by the progressive
        during-call loop). Returns the structured dict (LIVE_ARTIFACT_SCHEMA shape)."""
        from google import genai
        from google.genai import types
        # Bounds EVERY HTTP call this client makes (upload, ACTIVE-state polls,
        # generate_content) — nothing bounded these before, and a pathological
        # generation blocked for 5+ minutes with no way to abort it.
        client = genai.Client(api_key=self._api_key,
                              http_options=types.HttpOptions(timeout=settings.live_gemini_request_timeout_s * 1000))
        return self._gen_one(client, audio_path, prompt=prompt, images=None, want_structured=True)

    def _transcribe_windowed(self, client, audio_path: str, duration_s: float, *, prompt: str) -> dict | None:
        """Long call → overlapping ~20-min windows, each its own Gemini call, merged.
        A single window failure is logged and skipped (the rest still land)."""
        window_s = max(120, settings.live_gemini_window_s)
        overlap_s = max(0, min(settings.live_gemini_overlap_s, window_s // 2))
        step = max(60, window_s - overlap_s)
        bounds: list = []
        t = 0.0
        while t < duration_s:
            w1 = min(duration_s, t + window_s)
            bounds.append((t, w1))
            if w1 >= duration_s:
                break
            t += step
        logger.info("gemini windowed: %.0fs audio → %d windows (%ds win / %ds overlap)",
                    duration_s, len(bounds), window_s, overlap_s)
        parts: list = []
        for (w0, w1) in bounds:
            win = None
            try:
                win = _cut_audio_window(audio_path, w0, w1)
                st = self._gen_one(client, win, prompt=prompt, images=None, want_structured=True)
                if st:
                    parts.append((int(w0 * 1000), st))
            except Exception as exc:  # noqa: BLE001 — a bad window must not sink the whole call
                logger.warning("gemini window [%.0f,%.0f] failed: %s", w0, w1, exc)
            finally:
                if win:
                    try:
                        os.unlink(win)
                    except OSError:
                        pass
        return _merge_windows(parts)

    def transcribe_file(self, audio_path, *, prompt="", images=None, want_structured=False) -> TranscriptionResult:
        from google import genai
        from google.genai import types
        t0 = time.time()
        client = genai.Client(api_key=self._api_key,
                              http_options=types.HttpOptions(timeout=settings.live_gemini_request_timeout_s * 1000))
        model = self.cfg.get("model") or "gemini-flash-latest"
        duration_s = _audio_duration_s(audio_path)
        # Long call → window it (keeps output < 64k + sharpens extraction). Short call
        # or no ffmpeg → a single whole-file call (the original path, unchanged).
        if want_structured and duration_s > settings.live_gemini_window_threshold_s and _ffmpeg_available():
            structured = self._transcribe_windowed(client, audio_path, duration_s, prompt=prompt)
        else:
            # Single whole-file call: transcode non-safe containers (.webm/opus) to WAV
            # first, else Gemini mis-detects them as video and the upload fails.
            src, tmp_wav = audio_path, None
            if _ffmpeg_available() and not str(audio_path).lower().endswith(_GEMINI_SAFE_AUDIO):
                try:
                    tmp_wav = _transcode_to_wav(audio_path)
                    src = tmp_wav
                except Exception as exc:  # noqa: BLE001 — fall back to raw upload
                    logger.warning("gemini single-call transcode failed, uploading raw: %s", exc)
            try:
                structured = self._gen_one(client, src, prompt=prompt, images=images, want_structured=want_structured)
            finally:
                if tmp_wav and os.path.exists(tmp_wav):
                    try:
                        os.unlink(tmp_wav)
                    except OSError:
                        pass
        transcript = (structured or {}).get("transcript", []) if structured else []
        segs = [{"t0_ms": t.get("t0_ms", 0), "t1_ms": t.get("t1_ms", 0),
                 "text": t.get("text", ""), "speaker": t.get("speaker")} for t in transcript]
        return {"segments": segs, "structured": structured, "engine": self.name, "model": model,
                "tokens_used": 0, "cost_usd": 0.0, "duration_s": round(time.time() - t0, 2)}


def _parse_gemini_json(text: str | None) -> dict | None:
    if not text:
        return None
    try:
        from app.llm import _extract_json      # module-level, importable (17 §4.3)
        return _extract_json(text)
    except Exception:  # noqa: BLE001
        import json
        try:
            return json.loads(text)
        except Exception:  # noqa: BLE001
            return None


def build_engine(engine: str, resolved: dict):
    """Construct the engine object for a resolved-config dict (keys from the env)."""
    if engine == "faster_whisper":
        return FasterWhisperEngine(resolved)
    key = _effective_transcription_key(engine, resolved.get("api_key"))
    if engine == "gemini":
        return GeminiEngine(resolved, api_key=key)
    if engine == "openai":
        return _OpenAICompatWhisper(resolved, api_key=key, default_model="whisper-1")
    if engine == "groq":
        return GroqWhisperEngine(resolved, base_url=resolved.get("endpoint") or settings.groq_base_url,
                                 api_key=key, default_model="whisper-large-v3-turbo")
    raise ValueError(f"unknown transcription engine: {engine}")


def transcribe(
    audio_path: str,
    *,
    role: str = "primary",
    event_type: str | None = None,
    embargo_at=None,
    event_config: dict | None = None,
    images: list[str] | None = None,
    want_structured: bool = False,
    db=None,
) -> TranscriptionResult:
    """Resolve → try the fallback chain (skip unavailable, advance on error) →
    return the first success. A force-local event never advances to cloud."""
    resolved = resolve_transcription_engine(role, event_type=event_type, embargo_at=embargo_at,
                                            event_config=event_config, db=db)
    chain = _fallback_chain(resolved)
    last_err: Exception | None = None
    for engine_name in chain:
        eng = build_engine(engine_name, {**resolved, "engine": engine_name,
                                         "model": resolved["model"] if engine_name == resolved["engine"]
                                         else ENGINE_DEFAULT_MODEL.get(engine_name, "")})
        ok, _detail = eng.is_available()
        if not ok:
            continue
        try:
            _prompt = prompt_with_vocab((event_config or {}).get("vocabulary")) or (event_config or {}).get("prompt", "")
            return eng.transcribe_file(audio_path, prompt=_prompt,
                                       images=images, want_structured=(want_structured and engine_name == "gemini"))
        except Exception as exc:  # noqa: BLE001 — advance the chain
            logger.warning("transcription engine %s failed: %s", engine_name, exc)
            last_err = exc
    raise RuntimeError(f"all transcription engines failed for role={role}: {last_err}")


def cost_rate(engine: str) -> float:
    return COST_RATES_USD_PER_HR.get(engine, 0.0)

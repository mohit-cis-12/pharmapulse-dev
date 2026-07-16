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
import socket
import time
from typing import Protocol, TypedDict

from app.config import settings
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
        return {"engine": "gemini", "model": ENGINE_DEFAULT_MODEL["gemini"],
                "api_key": "", "endpoint": "", "fallback_engine": None,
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
                "api_key": (row.api_key or "").strip(),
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


class GeminiEngine:
    name = "gemini"

    def __init__(self, cfg: dict, *, api_key: str | None = None):
        self.cfg = cfg
        self._api_key = api_key

    def is_available(self) -> tuple[bool, str]:
        return (bool(self._api_key), "ready" if self._api_key else "no API key")

    def warm(self) -> None:
        return None

    def transcribe_file(self, audio_path, *, prompt="", images=None, want_structured=False) -> TranscriptionResult:
        from google import genai
        from google.genai import types
        t0 = time.time()
        client = genai.Client(api_key=self._api_key)
        uploaded = client.files.upload(file=audio_path)
        parts = [uploaded]
        for img in images or []:
            parts.append(client.files.upload(file=img))
        cfg_kwargs = {"response_mime_type": "application/json"}
        if want_structured:
            cfg_kwargs["response_schema"] = LIVE_ARTIFACT_SCHEMA
        cfg_kwargs["max_output_tokens"] = int(self.cfg.get("params", {}).get("max_output_tokens", 32000)) \
            if isinstance(self.cfg.get("params"), dict) else 32000
        default_prompt = (
            "Transcribe and structure this pharmaceutical earnings/investor call. Preserve drug brand "
            "names, INN/generic names, mechanisms of action, trial names/acronyms, gene/target symbols, "
            "dosages and regulatory terms EXACTLY as intended (correct obvious mis-hearings), and keep "
            "every financial figure and named asset verbatim. Never invent facts that were not spoken."
        )
        resp = client.models.generate_content(
            model=self.cfg.get("model") or "gemini-flash-latest",
            contents=[prompt or default_prompt, *parts],
            config=types.GenerateContentConfig(**cfg_kwargs),
        )
        structured = _parse_gemini_json(resp.text)
        transcript = structured.get("transcript", []) if structured else []
        segs = [{"t0_ms": t.get("t0_ms", 0), "t1_ms": t.get("t1_ms", 0),
                 "text": t.get("text", ""), "speaker": t.get("speaker")} for t in transcript]
        return {"segments": segs, "structured": structured, "engine": self.name,
                "model": self.cfg.get("model") or "gemini-flash-latest",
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
            return eng.transcribe_file(audio_path, prompt=(event_config or {}).get("prompt", ""),
                                       images=images, want_structured=(want_structured and engine_name == "gemini"))
        except Exception as exc:  # noqa: BLE001 — advance the chain
            logger.warning("transcription engine %s failed: %s", engine_name, exc)
            last_err = exc
    raise RuntimeError(f"all transcription engines failed for role={role}: {last_err}")


def cost_rate(engine: str) -> float:
    return COST_RATES_USD_PER_HR.get(engine, 0.0)

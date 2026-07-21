"""CI Scientists Live — the SINGLE transcription-engine catalog (DOCS 17 §4.1/§9).

Both ``GET /live/config`` (the New-Event / pre-flight form) and
``GET /transcription-settings`` (the Live Models Settings tab, Phase 2) read
engine/model/cost options from HERE, so the two surfaces can never disagree
(the de-conflict required by 17 §9). ``app/live/transcription.py`` (Phase 2) also
imports ``ENGINE_MATRIX`` / ``ENGINE_DEFAULT_MODEL`` from this module — one source
of truth for the whole engine layer.

Cost figures are ESTIMATES — verify provider pricing at build; never assert them
as guarantees (18 §3).
"""
from __future__ import annotations

# Which engines are valid per role. The interim `live` pane accepts fast cloud
# STT (Groq turbo / OpenAI / Gemini) so NON-embargoed calls offload the pane to
# the cloud and concurrency scales past the box's ~4-5 local-decode ceiling;
# faster_whisper stays the terminal local fallback for embargoed/congress/offline.
ENGINE_MATRIX: dict[str, list[str]] = {
    "primary": ["gemini", "openai", "groq", "faster_whisper"],
    "live": ["groq", "openai", "gemini", "faster_whisper"],
}

# Model follows engine — never hand a whisper id to Gemini (17 §4.2).
# gemini-3.1-flash-lite = the IN-CALL model only (cheapest tier — cost was the
# deciding factor for the live pane, where speed matters more than the last bit of
# accuracy). VERIFIED against a real key before shipping: accepts audio input, the
# LIVE_ARTIFACT_SCHEMA structured-JSON schema, and thinking_budget=0; with the
# per-event vocabulary glossary applied (prompt_with_vocab) it correctly transcribed
# Kisqali/ribociclib/Piqray in a real audio test — without the glossary it mis-heard
# "Kisqali" as "Kiskali", so this tier leans on the glossary more than flash did.
# This constant does NOT affect the shipped/final transcript — that's
# settings.live_gemini_final_model (gemini-pro-latest), resolved separately in
# app/live/transcription.py::resolve_transcription_engine for role="primary".
ENGINE_DEFAULT_MODEL: dict[str, str] = {
    "gemini": "gemini-3.1-flash-lite",
    "openai": "whisper-1",
    "groq": "whisper-large-v3-turbo",
    "faster_whisper": "distil-large-v3",
}

ENGINE_LABELS: dict[str, str] = {
    "gemini": "Google Gemini — whole-file transcribe + structure in one call",
    "openai": "OpenAI Whisper API",
    "groq": "Groq Whisper — fast cloud",
    "faster_whisper": "Local Whisper — offline, no API cost (always the safety net)",
}

# Curated model choices per engine (the UI adds a Custom… option on top).
TRANSCRIPTION_MODEL_OPTIONS: dict[str, list[str]] = {
    "gemini": ["gemini-flash-latest", "gemini-pro-latest", "gemini-2.0-flash"],
    "openai": ["whisper-1"],
    "groq": ["whisper-large-v3-turbo", "whisper-large-v3"],
    "faster_whisper": ["distil-large-v3", "small.en", "medium.en", "large-v3"],
}

# Rough $/hr-of-audio estimates — VERIFY pricing at build; UI shows "est." (18 §3).
COST_RATES_USD_PER_HR: dict[str, float] = {
    "gemini": 0.30,
    "openai": 0.36,
    "groq": 0.04,
    "faster_whisper": 0.0,
}

# The terminal local fallback — always appended to any fallback chain and never
# user-removable, so the transcript always completes locally (17 §4.2).
TERMINAL_FALLBACK_ENGINE = "faster_whisper"

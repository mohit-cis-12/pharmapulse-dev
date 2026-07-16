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
# gemini-flash-latest = the rolling "latest flash" alias (multimodal/audio-capable);
# pinned gemini-2.5-flash was retired for new API keys, so use the alias to avoid
# re-deprecation (verified working against a real key + the LIVE_ARTIFACT_SCHEMA).
ENGINE_DEFAULT_MODEL: dict[str, str] = {
    "gemini": "gemini-flash-latest",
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

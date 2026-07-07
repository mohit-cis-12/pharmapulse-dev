"""CI Scientists Live — create the live-event capture tables (idempotent).

Creates the 8 ``live_*`` tables (events, sessions, audio_chunks, transcript
segments, slides, markers, artifacts, ship_log) PLUS the ``transcription_configs``
AUDIO-engine registry (17 §4.1). Mirrors ``scripts/create_trial_change_tables.py``:
SQLAlchemy ``Base.metadata.create_all(..., checkfirst=True)`` so re-running on
every ``docker compose up`` is a safe no-op.

Wired into the docker-compose init chain AFTER create_event_tables.py, BEFORE
create_orphan_tables.py/create_missing_tables.py, FOLLOWED BY seed_live_defaults.py
(04 §2, 18 §5). NO ``CREATE EXTENSION pgcrypto`` — ``gen_random_uuid()`` is a core
PG13+ builtin on the timescaledb-ha:pg16 image (18 §8).

Run with:  python scripts/create_live_event_tables.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.database import Base, engine  # noqa: E402
from app.models.live_event import LIVE_EVENT_TABLES  # noqa: E402
from app.models.transcription_config import TranscriptionConfig  # noqa: E402


def create() -> None:
    Base.metadata.create_all(
        bind=engine,
        tables=[*LIVE_EVENT_TABLES, TranscriptionConfig.__table__],
        checkfirst=True,
    )
    print(
        "create_live_event_tables: live_events, live_sessions, live_audio_chunks, "
        "live_transcript_segments, live_slides, live_markers, live_artifacts, "
        "live_ship_log, transcription_configs ready."
    )


if __name__ == "__main__":
    create()

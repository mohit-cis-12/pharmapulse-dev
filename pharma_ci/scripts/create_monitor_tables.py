"""Slice 3.1 (P022-S001 / P038-S001) — create the saved-screen + monitor tables (idempotent).

Creates saved_screens, monitors, monitor_states, monitor_events with
checkfirst, so it is safe to re-run in the init chain or by hand.

Run with:  python scripts/create_monitor_tables.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.database import Base, engine  # noqa: E402
from app.models.monitors import (  # noqa: E402
    Monitor,
    MonitorEvent,
    MonitorState,
    SavedScreen,
)


def create() -> None:
    Base.metadata.create_all(
        bind=engine,
        tables=[
            SavedScreen.__table__,
            Monitor.__table__,
            MonitorState.__table__,
            MonitorEvent.__table__,
        ],
        checkfirst=True,
    )
    print(
        "create_monitor_tables: saved_screens, monitors, monitor_states, "
        "monitor_events ready."
    )


if __name__ == "__main__":
    create()

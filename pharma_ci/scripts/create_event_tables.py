"""Create the curated event-history table (curated_events).

Idempotent create_all (mirrors create_intelligence_tables.py) — safe to re-run in
the init chain or by hand.

Run with:  python scripts/create_event_tables.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import app.models  # noqa: F401,E402  — registers every model on Base.metadata
from app.database import Base, engine  # noqa: E402
from app.models.event import CuratedEvent  # noqa: E402


def create() -> None:
    Base.metadata.create_all(bind=engine, tables=[CuratedEvent.__table__])
    print("create_event_tables: ensured curated_events exists.")


if __name__ == "__main__":
    create()

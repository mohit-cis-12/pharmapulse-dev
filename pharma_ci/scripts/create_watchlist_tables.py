"""Create the entity_follows table (per-user 'follow' rows for the watchlist).

Mirrors create_workflow_tables.py — idempotent create_all, safe to re-run in
the init chain.

Run with:  python scripts/create_watchlist_tables.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import app.models  # noqa: F401,E402  — registers every model on Base.metadata
from app.database import Base, engine  # noqa: E402
from app.models.user import EntityFollow, SavedSearch  # noqa: E402


def create() -> None:
    Base.metadata.create_all(
        bind=engine, tables=[EntityFollow.__table__, SavedSearch.__table__]
    )
    print("create_watchlist_tables: ensured entity_follows + saved_searches tables exist.")


if __name__ == "__main__":
    create()

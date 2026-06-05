"""Create the Tier-2 intelligence tables (landscape_trials, catalysts, signals).

Idempotent create_all (mirrors create_watchlist_tables.py) — safe to re-run in
the init chain or by hand.

Run with:  python scripts/create_intelligence_tables.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import app.models  # noqa: F401,E402  — registers every model on Base.metadata
from app.database import Base, engine  # noqa: E402
from app.models.intelligence import Catalyst, LandscapeTrial, Signal  # noqa: E402


def create() -> None:
    Base.metadata.create_all(
        bind=engine,
        tables=[LandscapeTrial.__table__, Catalyst.__table__, Signal.__table__],
    )
    print("create_intelligence_tables: ensured landscape_trials, catalysts, signals exist.")


if __name__ == "__main__":
    create()

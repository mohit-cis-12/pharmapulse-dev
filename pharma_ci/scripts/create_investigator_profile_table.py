"""Slice 3.4 (P020-S001 / P027-S001) — create the investigator_profiles table (idempotent).

Creates the materialized investigator/KOL projection table with checkfirst, so
it is safe to re-run in the init chain or by hand. The table is populated by
``app.investigator_profiles.refresh_investigator_profiles`` (runs on every
landscape sync and behind POST /investigators/refresh).

Run with:  python scripts/create_investigator_profile_table.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import app.models  # noqa: F401,E402  — registers every model on Base.metadata
from app.database import Base, engine  # noqa: E402
from app.models.intelligence import InvestigatorProfile  # noqa: E402


def create() -> None:
    Base.metadata.create_all(
        bind=engine,
        tables=[InvestigatorProfile.__table__],
        checkfirst=True,
    )
    print("create_investigator_profile_table: investigator_profiles ready.")


if __name__ == "__main__":
    create()

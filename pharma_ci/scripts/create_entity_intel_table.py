"""Create the entity_intel table (idempotent). Runs in the init chain.

Stores accumulated per-entity background intel distilled from shipped client
alerts (the Final-Alert Debrief feature).

Run:  python scripts/create_entity_intel_table.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import app.models  # noqa: F401,E402  — registers models on Base.metadata
from app.database import Base, engine  # noqa: E402
from app.models.entity_intel import EntityIntel  # noqa: E402


def create() -> None:
    Base.metadata.create_all(bind=engine, tables=[EntityIntel.__table__])
    print("create_entity_intel_table: ensured entity_intel table exists.")


if __name__ == "__main__":
    create()

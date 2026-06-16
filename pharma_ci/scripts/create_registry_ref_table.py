"""Slice 4.1 (D11 P075-S001) — create the trial_registry_refs table (idempotent).

Creates the multi-registry coverage table with checkfirst, so it is safe to
re-run in the init chain or by hand. Rows are written by
``workers.registry_tasks.sync_registries`` (EU CTIS + WHO ICTRP adapters) and
read by ``GET /trials/{nct}/registries`` + ``GET /registries/summary``.

Run with:  python scripts/create_registry_ref_table.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import app.models  # noqa: F401,E402  — registers every model on Base.metadata
from app.database import Base, engine  # noqa: E402
from app.models.registry_refs import TrialRegistryRef  # noqa: E402


def create() -> None:
    Base.metadata.create_all(
        bind=engine,
        tables=[TrialRegistryRef.__table__],
        checkfirst=True,
    )
    print("create_registry_ref_table: trial_registry_refs ready.")


if __name__ == "__main__":
    create()

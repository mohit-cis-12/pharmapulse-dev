"""Phase 0 (scaling plan) — create ``aact_sync_state`` (N2.06; AACT cursor singleton).

The single-row cursor for the bulk AACT (ClinicalTrials.gov dump) sync — a
``CHECK (id = 1)`` singleton so there is exactly one cursor row. Tracks the NCT
cursor + total seen + last run.

DDL source of truth: MASTER-SCHEMA.md §1.3 / r3-ctgov-contract.md:93.

Run with:  python scripts/create_aact_sync_state_table.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import text  # noqa: E402

from app.database import engine  # noqa: E402

_STATEMENTS = [
    """
    CREATE TABLE IF NOT EXISTS aact_sync_state (
        id          SMALLINT PRIMARY KEY DEFAULT 1,
        nct_cursor  VARCHAR(20),
        total_seen  INTEGER,
        last_run_at TIMESTAMPTZ,
        CONSTRAINT aact_singleton CHECK (id = 1)
    )
    """,
]


def apply() -> None:
    with engine.begin() as conn:
        for stmt in _STATEMENTS:
            conn.execute(text(stmt))
    print("create_aact_sync_state_table: ensured aact_sync_state exists.")


if __name__ == "__main__":
    apply()

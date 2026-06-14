"""Phase 0 (scaling plan) — create ``change_backfill_cursors`` (N2.10; R10-G06).

The FIFO queue of indications still needing a CT.gov delta backfill. **R10-G06:**
columns reconciled to the consumer ``_upsert_backfill_cursor`` — the writer sets
``backfill_since``/``backfill_until`` and the FIFO reads ``enqueued_at`` (the
source's ``since_floor``/``cursor``/``updated_at`` names were never what the
consumer used). The FK ``indication -> therapy_areas.key`` (an improvement over
the source's bare PK) is KEPT.

DDL source of truth: MASTER-SCHEMA.md §1.3 (R10-G06) / r3-ctgov-contract.md:509-529.

Run with:  python scripts/create_change_backfill_queue.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import text  # noqa: E402

from app.database import engine  # noqa: E402

_STATEMENTS = [
    """
    CREATE TABLE IF NOT EXISTS change_backfill_cursors (
        indication     VARCHAR(32) PRIMARY KEY REFERENCES therapy_areas(key) ON DELETE CASCADE,
        backfill_since DATE        NOT NULL,                     -- oldest date still needing a delta scan
        backfill_until DATE        NOT NULL,                     -- the floor scanned forward from
        enqueued_at    TIMESTAMPTZ NOT NULL DEFAULT now()        -- FIFO key for _backfill_due
    )
    """,
    "CREATE INDEX IF NOT EXISTS ix_change_backfill_enqueued ON change_backfill_cursors (enqueued_at)",
]


def apply() -> None:
    with engine.begin() as conn:
        for stmt in _STATEMENTS:
            conn.execute(text(stmt))
    print("create_change_backfill_queue: ensured change_backfill_cursors exists (+1 index).")


if __name__ == "__main__":
    apply()

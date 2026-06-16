"""Phase 0 (scaling plan) — create ``backfill_runs`` (R8-S1; resumable checkpoint).

The resumable backfill checkpoint ``run_backfill`` reads/writes
(``load_cursor(name)`` / ``save_cursor(name, nxt)``); N4.02's
``create_restore_point`` hook also writes it. PK is ``name`` (the backfill
identity, e.g. 're_tag_mondo'). The early §B re-tag backfill (P1) runs under this
table, so it must exist in Phase 0. One of the five no-DDL tables (R8-S1).

DDL source of truth: MASTER-SCHEMA.md §1.2 (R8-S1) / r1-sequencing-rbac.md:138,150.

Run with:  python scripts/create_backfill_runs_table.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import text  # noqa: E402

from app.database import engine  # noqa: E402

_STATEMENTS = [
    """
    CREATE TABLE IF NOT EXISTS backfill_runs (
        name          VARCHAR(64) PRIMARY KEY,                  -- 're_tag_mondo' | 'recipient_email_user' | ...
        cursor        JSONB       NULL,                         -- keyset resume cursor (deterministic order)
        status        VARCHAR(16) NOT NULL DEFAULT 'running',   -- running | done | failed | paused
        rows_done     BIGINT      NOT NULL DEFAULT 0,
        restore_point VARCHAR(64) NULL,                         -- N4.02 named PITR target taken before the run
        started_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
        updated_at    TIMESTAMPTZ NULL
    )
    """,
]


def apply() -> None:
    with engine.begin() as conn:
        for stmt in _STATEMENTS:
            conn.execute(text(stmt))
    print("create_backfill_runs_table: ensured backfill_runs exists.")


if __name__ == "__main__":
    apply()

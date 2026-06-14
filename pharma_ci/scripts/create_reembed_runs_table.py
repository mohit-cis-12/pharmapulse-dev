"""Phase 0 (scaling plan) — create ``reembed_runs`` (M2.01; embedding-change saga).

The re-embed saga checkpoint for an embedding-model/dimension change: the
``embedding -> reset -> flip -> redbup -> done`` phase machine with resumable
cursors, so a model upgrade re-embeds the whole corpus into a new vector space
without losing place. ``UNIQUE(target_model, target_dim, started_at)`` keys each
re-embed run.

DDL source of truth: MASTER-SCHEMA.md §1.3 / r3-embedding-tail.md:49.

Run with:  python scripts/create_reembed_runs_table.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import text  # noqa: E402

from app.database import engine  # noqa: E402

_STATEMENTS = [
    """
    CREATE TABLE IF NOT EXISTS reembed_runs (
        id             UUID PRIMARY KEY DEFAULT gen_random_uuid(),
        target_model   VARCHAR(100) NOT NULL,
        target_dim     INTEGER      NOT NULL,
        phase          VARCHAR(24)  NOT NULL DEFAULT 'embedding',  -- embedding|reset|flip|redbup|done
        reembed_cursor JSONB        NULL,
        reset_cursor   JSONB        NULL,
        started_at     TIMESTAMPTZ  NOT NULL DEFAULT now(),
        completed_at   TIMESTAMPTZ  NULL,
        UNIQUE (target_model, target_dim, started_at)
    )
    """,
]


def apply() -> None:
    with engine.begin() as conn:
        for stmt in _STATEMENTS:
            conn.execute(text(stmt))
    print("create_reembed_runs_table: ensured reembed_runs exists.")


if __name__ == "__main__":
    apply()

"""Phase 0 (scaling plan) — create ``graph_build_runs`` (N1.04; epoch ledger).

The global-once trial-graph build ledger: one row per build epoch, with a
resumable ``pass_cursor``/``passes_done`` so a crashed build resumes mid-pass and
the graph build runs ONCE per cycle over the whole corpus (the global-once cost
guardrail). ``cycle_id`` is a LOGICAL ref to ``sync_cycles`` (no FK; the epoch
table is independent). The unique on ``epoch`` enforces one build per epoch.

DDL source of truth: MASTER-SCHEMA.md §1.3 / r2-lifecycle-consistency.md:324.

Run with:  python scripts/create_graph_build_runs_table.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import text  # noqa: E402

from app.database import engine  # noqa: E402

_STATEMENTS = [
    """
    CREATE TABLE IF NOT EXISTS graph_build_runs (
        id             UUID PRIMARY KEY DEFAULT gen_random_uuid(),
        epoch          BIGINT      NOT NULL,
        cycle_id       UUID        NULL,                          -- logical -> sync_cycles.id (no FK)
        scope          VARCHAR(16) NOT NULL DEFAULT 'incremental',
        status         VARCHAR(16) NOT NULL DEFAULT 'running',    -- running|completed|partial|failed
        pass_cursor    VARCHAR(48) NULL,
        passes_done    JSONB       NOT NULL DEFAULT '[]',
        started_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
        completed_at   TIMESTAMPTZ NULL,
        partial_reason TEXT        NULL
    )
    """,
    "CREATE UNIQUE INDEX IF NOT EXISTS uq_graph_build_runs_epoch ON graph_build_runs (epoch)",
    "CREATE INDEX IF NOT EXISTS ix_graph_build_runs_status ON graph_build_runs (status, epoch DESC)",
]


def apply() -> None:
    with engine.begin() as conn:
        for stmt in _STATEMENTS:
            conn.execute(text(stmt))
    print("create_graph_build_runs_table: ensured graph_build_runs exists (+2 indexes).")


if __name__ == "__main__":
    apply()

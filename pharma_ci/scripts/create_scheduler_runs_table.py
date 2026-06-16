"""P4-A8 (scaling) — create ``scheduler_runs`` (dispatch-tick observability).

One row per dispatch tick (written by ``feed_dispatch_tasks.dispatch_due_feeds``): which channel, how
many indications were due / dispatched, and a per-tier breakdown. With 3,000 indications a silently-
stalled longtail tier must be queryable, not vanish (principle 6 — health recorded + visible). The
``/admin/scheduling/health`` endpoint reads the registry's freshness; this table is the dispatch
HISTORY. Constant-size payload (few channels × tiers) regardless of indication count.

Idempotent raw DDL (``CREATE TABLE IF NOT EXISTS``) via ``engine.begin()``.

DDL source of truth: part-4.md §P4-A8.

Run with:  python scripts/create_scheduler_runs_table.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import text  # noqa: E402

from app.database import engine  # noqa: E402

_STATEMENTS = [
    """
    CREATE TABLE IF NOT EXISTS scheduler_runs (
        id              UUID         PRIMARY KEY DEFAULT gen_random_uuid(),
        channel         VARCHAR(16)  NOT NULL,                      -- publisher | google
        due             INTEGER      NOT NULL DEFAULT 0,
        dispatched      INTEGER      NOT NULL DEFAULT 0,
        tier_breakdown  JSONB        NOT NULL DEFAULT '{}'::jsonb,  -- {tier: count} of the dispatched set
        ran_at          TIMESTAMPTZ  NOT NULL DEFAULT now()
    )
    """,
    "CREATE INDEX IF NOT EXISTS ix_scheduler_runs_channel_ran "
    "ON scheduler_runs (channel, ran_at DESC)",
]


def apply() -> None:
    with engine.begin() as conn:
        for stmt in _STATEMENTS:
            conn.execute(text(stmt))
    print("create_scheduler_runs_table: ensured scheduler_runs exists (+1 index).")


if __name__ == "__main__":
    apply()

"""Phase 0 (scaling plan) — create ``sync_cycles`` (R8-S1; G12 fan-in counter).

The durable per-cycle fan-in counter ``finalize_watcher`` reads (``done >=
cycle.expected``). It is the **parent** of ``indication_sync_health.cycle_id``
and the logical target of ``graph_build_runs.cycle_id``, so it MUST be created
before ``create_indication_sync_health_table.py``. One of the five tables that
had NO ``CREATE`` DDL anywhere until MASTER-SCHEMA §1.2 supplied it — without it
a clean bring-up hits ``UndefinedTable`` on the first ``finalize_watcher`` call.

DDL source of truth: MASTER-SCHEMA.md §1.2 (R8-S1) / r1-scale-cost.md:516-533.

Run with:  python scripts/create_sync_cycles_table.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import text  # noqa: E402

from app.database import engine  # noqa: E402

_STATEMENTS = [
    """
    CREATE TABLE IF NOT EXISTS sync_cycles (
        id           UUID PRIMARY KEY DEFAULT gen_random_uuid(),
        started_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
        expected     INTEGER     NOT NULL DEFAULT 0,      -- due-set size snapshotted at chord launch (G12)
        finalized    BOOLEAN     NOT NULL DEFAULT false,
        partial      BOOLEAN     NOT NULL DEFAULT false,  -- finalized on a stragglers-timeout (recorded, not silent)
        completed_at TIMESTAMPTZ NULL
    )
    """,
    "CREATE INDEX IF NOT EXISTS ix_sync_cycles_open ON sync_cycles (finalized) WHERE finalized = false",
]


def apply() -> None:
    with engine.begin() as conn:
        for stmt in _STATEMENTS:
            conn.execute(text(stmt))
    print("create_sync_cycles_table: ensured sync_cycles exists (+1 partial index).")


if __name__ == "__main__":
    apply()

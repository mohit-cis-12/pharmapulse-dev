"""Phase 0 (scaling plan) — create ``dr_drill_runs`` (R8-S1; monthly DR record).

The monthly restore-verification record: one row per DR drill with the measured
RTO and the erasure-resurrection / audit-chain probe results (mechanism #4's DR
leg). One of the five no-DDL tables (R8-S1) — without it the DR drill writes to a
table nothing created.

DDL source of truth: MASTER-SCHEMA.md §1.2 (R8-S1) / r2-rbac-compliance-dr.md:182,199.

Run with:  python scripts/create_dr_drill_runs_table.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import text  # noqa: E402

from app.database import engine  # noqa: E402

_STATEMENTS = [
    """
    CREATE TABLE IF NOT EXISTS dr_drill_runs (
        id                UUID PRIMARY KEY DEFAULT gen_random_uuid(),
        drill_at          TIMESTAMPTZ NOT NULL DEFAULT now(),
        status            VARCHAR(16) NOT NULL DEFAULT 'running', -- ok | failed | running
        measured_rto_s    INTEGER     NULL,                       -- restore wall-clock, asserted < RTO target
        row_count_ok      BOOLEAN     NULL,                       -- articles/embeddings/kg_edges counts matched
        hnsw_ok           BOOLEAN     NULL,                       -- ANN index present + answers a query
        erasure_replay_ok BOOLEAN     NULL,                       -- M4.02 resurrection probe (PII still erased)
        audit_chain_ok    BOOLEAN     NULL,                       -- M4.03 chain verifier reconciled vs WORM anchor
        detail            TEXT        NULL
    )
    """,
    "CREATE INDEX IF NOT EXISTS ix_dr_drill_runs_at ON dr_drill_runs (drill_at DESC)",
]


def apply() -> None:
    with engine.begin() as conn:
        for stmt in _STATEMENTS:
            conn.execute(text(stmt))
    print("create_dr_drill_runs_table: ensured dr_drill_runs exists (+1 index).")


if __name__ == "__main__":
    apply()

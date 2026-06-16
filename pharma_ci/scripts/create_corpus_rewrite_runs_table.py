"""Phase 0 (scaling plan) — create ``corpus_rewrite_runs`` (P0-E1; mechanism #2).

The fleet-operation coordinator registry (K3.01). With one advisory-lock-per-plane
mutex it guarantees exactly one writer per membership plane and refuses a second
concurrent fleet-wide rewrite on a held plane lock — the PROPOSE->PROMOTE->DERIVE
plane authority. Pulled FORWARD into Phase 0 (split from P4-B12/P2-E19) so the
early §B re-tag backfill (P1) can run under ``acquire_planes`` and write the
staging column. Verbatim from r4-fleet-coordinator §2b.

DDL source of truth: MASTER-SCHEMA.md §1.3 / r4-fleet-coordinator.md:61.

Run with:  python scripts/create_corpus_rewrite_runs_table.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import text  # noqa: E402

from app.database import engine  # noqa: E402

_STATEMENTS = [
    """
    CREATE TABLE IF NOT EXISTS corpus_rewrite_runs (
        id           UUID PRIMARY KEY DEFAULT gen_random_uuid(),
        kind         VARCHAR(40)  NOT NULL,                      -- reembed|retag_full|retag_scoped|reconcile|...
        planes       TEXT[]       NOT NULL,                      -- {plane1_array,plane2_feeds,plane3_trials,...}
        scope_keys   TEXT[]       NULL,
        state        VARCHAR(16)  NOT NULL DEFAULT 'queued',     -- queued|running|done|failed|aborted
        phase        VARCHAR(24)  NULL,
        cursor       JSONB        NULL,
        lock_key     BIGINT       NOT NULL,
        requested_by VARCHAR(255) NULL,
        started_at   TIMESTAMPTZ  NULL,
        completed_at TIMESTAMPTZ  NULL,
        created_at   TIMESTAMPTZ  NOT NULL DEFAULT now()
    )
    """,
    "CREATE INDEX IF NOT EXISTS ix_corpus_rewrite_runs_active "
    "ON corpus_rewrite_runs (state) WHERE state IN ('queued','running')",
]


def apply() -> None:
    with engine.begin() as conn:
        for stmt in _STATEMENTS:
            conn.execute(text(stmt))
    print("create_corpus_rewrite_runs_table: ensured corpus_rewrite_runs exists (+1 partial index).")


if __name__ == "__main__":
    apply()

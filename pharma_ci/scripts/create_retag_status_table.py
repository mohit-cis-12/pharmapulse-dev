"""Phase 0 (scaling plan) — create ``indication_retag_status`` (N4.03).

Per-indication re-tag progress. N4.03 requires the §B re-tag COMPLETE before a
tenant go-live (so a new indication's corpus membership is fully derived before
its analysts can read it). The PK ``indication`` FKs ``therapy_areas.key``.

DDL source of truth: MASTER-SCHEMA.md §1.3 / r2-rbac-compliance-dr.md:304.

Run with:  python scripts/create_retag_status_table.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import text  # noqa: E402

from app.database import engine  # noqa: E402

_STATEMENTS = [
    """
    CREATE TABLE IF NOT EXISTS indication_retag_status (
        indication   VARCHAR(32) PRIMARY KEY REFERENCES therapy_areas(key) ON DELETE CASCADE,
        retag_state  VARCHAR(16) NOT NULL DEFAULT 'pending',     -- pending|running|complete
        rows_tagged  BIGINT      NOT NULL DEFAULT 0,
        completed_at TIMESTAMPTZ NULL
    )
    """,
]


def apply() -> None:
    with engine.begin() as conn:
        for stmt in _STATEMENTS:
            conn.execute(text(stmt))
    print("create_retag_status_table: ensured indication_retag_status exists.")


if __name__ == "__main__":
    apply()

"""Phase 0 (scaling plan) — create ``export_budget`` (N4.05; per-tenant export cap).

Per-tenant daily export budget — the composition-discipline cap on bulk data
egress (mechanism #3 on the export axis). ``tenant_id`` is a logical ref (or a
user id for internal exports). PK ``(tenant_id, window_day)`` makes the daily
counter an upsert target.

DDL source of truth: MASTER-SCHEMA.md §1.3 / r2-rbac-compliance-dr.md:246.

Run with:  python scripts/create_export_budget_table.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import text  # noqa: E402

from app.database import engine  # noqa: E402

_STATEMENTS = [
    """
    CREATE TABLE IF NOT EXISTS export_budget (
        tenant_id    UUID    NOT NULL,
        window_day   DATE    NOT NULL,
        row_count    BIGINT  NOT NULL DEFAULT 0,
        export_count INTEGER NOT NULL DEFAULT 0,
        PRIMARY KEY (tenant_id, window_day)
    )
    """,
]


def apply() -> None:
    with engine.begin() as conn:
        for stmt in _STATEMENTS:
            conn.execute(text(stmt))
    print("create_export_budget_table: ensured export_budget exists.")


if __name__ == "__main__":
    apply()

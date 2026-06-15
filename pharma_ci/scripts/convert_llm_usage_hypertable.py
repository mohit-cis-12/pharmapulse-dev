"""P4-F3 (scaling) — convert ``llm_usage`` to a TimescaleDB hypertable + 365-day retention (G24).

The cost ledger (P0-D1 / P4-D4) grows one row per LLM call forever; at scale that's the highest-
insert-rate table after ``articles`` (itself already a hypertable). Partitioning it by ``created_at``
gives time-bucketed chunks (fast time-range cost queries + cheap chunk-drop retention) instead of one
ever-growing heap. The composite PK ``(id, created_at)`` already includes the partition column, so the
conversion is valid.

Idempotent + SAFE on an empty/low-row table: ``create_hypertable(..., if_not_exists => TRUE,
migrate_data => TRUE)`` no-ops if already converted and migrates any existing rows. The retention
policy drops chunks older than 365 days (registered once; ``if_not_exists``). Requires the timescaledb
extension (already present — ``articles`` is a hypertable).

DDL source of truth: part-4.md §P4-F3 (G24).

Run with:  python scripts/convert_llm_usage_hypertable.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import text  # noqa: E402

from app.database import engine  # noqa: E402

_STATEMENTS = [
    "SELECT create_hypertable('llm_usage', 'created_at', "
    "if_not_exists => TRUE, migrate_data => TRUE)",
    "SELECT add_retention_policy('llm_usage', INTERVAL '365 days', if_not_exists => TRUE)",
]


def apply() -> None:
    with engine.begin() as conn:
        # No-op cleanly if timescaledb isn't installed (e.g. a plain-Postgres dev DB) — the ledger
        # still works as a heap table; only the partitioning/retention is skipped.
        has_ts = conn.execute(
            text("SELECT 1 FROM pg_extension WHERE extname = 'timescaledb'")
        ).scalar()
        if not has_ts:
            print("convert_llm_usage_hypertable: timescaledb not installed — skipped (heap table).")
            return
        for stmt in _STATEMENTS:
            conn.execute(text(stmt))
    print("convert_llm_usage_hypertable: llm_usage is a hypertable (+365-day retention).")


if __name__ == "__main__":
    apply()

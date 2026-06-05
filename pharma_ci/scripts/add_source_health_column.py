"""Add ``health_notified_at`` (timestamptz) to the ``sources`` table.

Tracks whether a source-health alert has already been sent for the current
unhealthy episode (so the monitor alerts on transitions, not every hour).
Idempotent via IF NOT EXISTS — safe to re-run in the init chain.

Run with:  python scripts/add_source_health_column.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import text  # noqa: E402

from app.database import engine  # noqa: E402

_STATEMENT = (
    "ALTER TABLE sources ADD COLUMN IF NOT EXISTS health_notified_at "
    "TIMESTAMPTZ"
)


def apply() -> None:
    with engine.begin() as conn:
        conn.execute(text(_STATEMENT))
    print("add_source_health_column: ensured sources.health_notified_at exists.")


if __name__ == "__main__":
    apply()

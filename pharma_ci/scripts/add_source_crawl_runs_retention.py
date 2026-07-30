"""Add a 90-day retention policy to the source_crawl_runs hypertable.

This table records every single fetch attempt by the crawler. It is operational
exhaust, not core business data. Left unbounded, it grows indefinitely and will
exhaust the VM's memory during index traversals or disk space. This script sets
a TimescaleDB retention policy to automatically drop chunks older than 90 days.

Run with: python scripts/add_source_crawl_runs_retention.py
"""
from __future__ import annotations

import sys
from pathlib import Path

# Add the parent directory to sys.path so we can import 'app'
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import text
from app.database import engine

RETENTION = "90 days"

# TimescaleDB's native retention. `if_not_exists => true` makes this idempotent,
# which the init chain requires - it re-runs this on EVERY deploy. Verified on
# staging: a second run returns -1 with `NOTICE: retention policy already exists
# for hypertable "source_crawl_runs", skipping` and leaves exactly one policy.
#
# Retention drops whole chunks by the hypertable's time dimension, which for
# source_crawl_runs is `started_at` (set in alembic 0001). It never deletes
# individual rows, so a chunk survives until ALL of its rows age out.
ADD_RETENTION_SQL = f"""
SELECT add_retention_policy('source_crawl_runs', INTERVAL '{RETENTION}', if_not_exists => true)
"""


def apply() -> None:
    with engine.begin() as conn:
        try:
            conn.execute(text(ADD_RETENTION_SQL))
            print(
                f"add_source_crawl_runs_retention: {RETENTION} retention policy "
                "enforced on source_crawl_runs."
            )
        except Exception as exc:
            # Belt-and-braces for a TimescaleDB build without `if_not_exists`.
            if "already has a retention policy" in str(exc).lower():
                print("add_source_crawl_runs_retention: policy already exists, skipping.")
            else:
                raise


if __name__ == "__main__":
    apply()
"""Phase 0 (scaling plan) — create ``feed_fetch_state`` (r1-scale; per-feed cursors).

Per-feed per-channel fetch cursors so each indication's news fetch resumes from
where it left off (the staged/rotating fetch the Tracked-Set Coverage invariant
sits above). ``feed_key`` is **VARCHAR(32)** [RECONCILED from the source's
VARCHAR(64)] to match the single key convention and FK ``therapy_areas.key``.

DDL source of truth: MASTER-SCHEMA.md §1.3 (feed_key VARCHAR(64)->VARCHAR(32) fix)
/ r1-scale-cost.md:850.

Run with:  python scripts/create_feed_fetch_state_tables.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import text  # noqa: E402

from app.database import engine  # noqa: E402

_STATEMENTS = [
    """
    CREATE TABLE IF NOT EXISTS feed_fetch_state (
        feed_key   VARCHAR(32) NOT NULL REFERENCES therapy_areas(key) ON DELETE CASCADE,  -- was VARCHAR(64)
        channel    VARCHAR(16) NOT NULL,                          -- google | freshrss | ...
        cursor     JSONB       NULL,
        fetched_at TIMESTAMPTZ NULL,
        PRIMARY KEY (feed_key, channel)
    )
    """,
]


def apply() -> None:
    with engine.begin() as conn:
        for stmt in _STATEMENTS:
            conn.execute(text(stmt))
    print("create_feed_fetch_state_tables: ensured feed_fetch_state exists.")


if __name__ == "__main__":
    apply()

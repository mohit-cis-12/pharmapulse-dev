"""Add ``last_fetch_at`` to ``feed_filter_configs`` for the UI's fetch stat.

The Alembic baseline doesn't include this column; mirroring the pattern in
``add_article_columns.py`` we ALTER TABLE in-place with IF NOT EXISTS so the
script is idempotent and safe to re-run on every ``docker compose up``.

Run with:  python scripts/add_fetch_state_column.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import text  # noqa: E402

from app.database import engine  # noqa: E402


def apply() -> None:
    with engine.begin() as conn:
        conn.execute(
            text(
                "ALTER TABLE feed_filter_configs "
                "ADD COLUMN IF NOT EXISTS last_fetch_at TIMESTAMPTZ"
            )
        )
    print("add_fetch_state_column: ensured feed_filter_configs.last_fetch_at exists.")


if __name__ == "__main__":
    apply()

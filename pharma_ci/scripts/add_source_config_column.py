"""Add ``scrapegraph_config`` (JSONB) to the ``sources`` table.

Per-source config for the multi-step listing crawl (CSS selectors, extraction
mode, feed_key, recency window, LLM provider). Added in-place with IF NOT
EXISTS so it is idempotent and safe to re-run on every ``docker compose up``,
matching the other ``add_*_column`` bootstrap scripts.

Run with:  python scripts/add_source_config_column.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import text  # noqa: E402

from app.database import engine  # noqa: E402

_STATEMENT = (
    "ALTER TABLE sources ADD COLUMN IF NOT EXISTS scrapegraph_config JSONB"
)


def apply() -> None:
    """Run the ALTER statement; idempotent via IF NOT EXISTS."""
    with engine.begin() as conn:
        conn.execute(text(_STATEMENT))
    print("add_source_config_column: ensured sources.scrapegraph_config exists.")


if __name__ == "__main__":
    apply()

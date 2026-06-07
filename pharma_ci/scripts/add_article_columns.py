"""Add feed_key / keyword_priority / keyword_group / publisher to articles.

The Alembic baseline pre-dates the keyword-rule-driven pipeline. Rather than
writing a new migration revision (which would conflict with the hypertable
reshape in 0001_initial_schema.py), we ALTER TABLE in-place with IF NOT EXISTS
guards — idempotent and safe to re-run on every ``docker compose up``.

Run with:  python scripts/add_article_columns.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import text  # noqa: E402

from app.database import engine  # noqa: E402

# Tuple of (column DDL, index DDL-or-None). IF NOT EXISTS keeps re-runs idempotent.
_COLUMN_STATEMENTS = [
    (
        "ALTER TABLE articles ADD COLUMN IF NOT EXISTS feed_key VARCHAR(32)",
        "CREATE INDEX IF NOT EXISTS ix_articles_feed_key ON articles (feed_key)",
    ),
    (
        "ALTER TABLE articles ADD COLUMN IF NOT EXISTS keyword_priority VARCHAR(16)",
        None,
    ),
    (
        "ALTER TABLE articles ADD COLUMN IF NOT EXISTS keyword_group INTEGER",
        None,
    ),
    (
        "ALTER TABLE articles ADD COLUMN IF NOT EXISTS publisher VARCHAR(512)",
        None,
    ),
    # event_date / content_type / source_tier live on the ORM Article model, so a
    # FRESH database gets them via create_all() in 0001_initial_schema.py. On an
    # EXISTING database (e.g. production) they must be ALTER'd in BEFORE any script
    # selects articles via the ORM (e.g. backfill_feed_phase0.py) — otherwise the
    # full-column SELECT fails with "column articles.event_date does not exist".
    (
        "ALTER TABLE articles ADD COLUMN IF NOT EXISTS event_date TIMESTAMPTZ",
        "CREATE INDEX IF NOT EXISTS ix_articles_event_date ON articles (event_date)",
    ),
    (
        "ALTER TABLE articles ADD COLUMN IF NOT EXISTS content_type VARCHAR(32)",
        "CREATE INDEX IF NOT EXISTS ix_articles_content_type ON articles (content_type)",
    ),
    (
        "ALTER TABLE articles ADD COLUMN IF NOT EXISTS source_tier INTEGER",
        None,
    ),
]


def apply() -> None:
    """Run the ALTER + CREATE INDEX statements; report what each does."""
    with engine.begin() as conn:
        for alter, index in _COLUMN_STATEMENTS:
            conn.execute(text(alter))
            if index:
                conn.execute(text(index))
    print(f"add_article_columns: applied {len(_COLUMN_STATEMENTS)} ALTERs.")


if __name__ == "__main__":
    apply()

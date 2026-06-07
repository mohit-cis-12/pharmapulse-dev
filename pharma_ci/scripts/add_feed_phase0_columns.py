"""Feed redesign Phase 0 — add event_date / content_type / source_tier to
articles, and subject_match / materiality to article_ai_analysis.

ALTER-in-place with IF NOT EXISTS guards (idempotent, safe on every
``docker compose up``) — same approach as add_article_columns.py.

Run with:  python scripts/add_feed_phase0_columns.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import text  # noqa: E402

from app.database import engine  # noqa: E402

_STATEMENTS = [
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
    (
        "ALTER TABLE article_ai_analysis ADD COLUMN IF NOT EXISTS subject_match BOOLEAN",
        None,
    ),
    (
        "ALTER TABLE article_ai_analysis ADD COLUMN IF NOT EXISTS materiality INTEGER",
        "CREATE INDEX IF NOT EXISTS ix_article_ai_analysis_materiality "
        "ON article_ai_analysis (materiality)",
    ),
]


def apply() -> None:
    with engine.begin() as conn:
        for alter, index in _STATEMENTS:
            conn.execute(text(alter))
            if index:
                conn.execute(text(index))
    print(f"add_feed_phase0_columns: applied {len(_STATEMENTS)} ALTERs.")


if __name__ == "__main__":
    apply()

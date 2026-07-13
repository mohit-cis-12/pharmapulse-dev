"""Add articles.feed_category — the reader-facing feed-category bucket that the
feed's category filter groups on (news | company_pr | newswire | regulatory |
filing | pubmed | clinical_trial | conference).

ALTER-in-place with IF NOT EXISTS guards (idempotent, safe on every
``docker compose up``) — same approach as add_feed_phase0_columns.py.
reconcile_schema.py also adds this column from the ORM model, but this eager
script keeps the ADD and its index together and runs in the documented init
chain right beside the other add_* steps.

Run with:  python scripts/add_feed_category_column.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import text  # noqa: E402

from app.database import engine  # noqa: E402

_STATEMENTS = [
    (
        "ALTER TABLE articles ADD COLUMN IF NOT EXISTS feed_category VARCHAR(32)",
        "CREATE INDEX IF NOT EXISTS ix_articles_feed_category "
        "ON articles (feed_category)",
    ),
]


def apply() -> None:
    with engine.begin() as conn:
        for alter, index in _STATEMENTS:
            conn.execute(text(alter))
            if index:
                conn.execute(text(index))
    print(f"add_feed_category_column: applied {len(_STATEMENTS)} ALTER(s).")


if __name__ == "__main__":
    apply()

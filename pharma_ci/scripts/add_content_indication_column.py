"""Add article_ai_analysis.content_indications (TEXT[]).

Content-derived indications (what the article is ABOUT) kept separate from the
feed-stamped ``indications`` routing key. ALTER-in-place with IF NOT EXISTS so it
is idempotent and safe on every ``docker compose up`` (same pattern as
add_feed_phase0_columns.py).

Run with:  python scripts/add_content_indication_column.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import text  # noqa: E402

from app.database import engine  # noqa: E402

_STATEMENTS = [
    "ALTER TABLE article_ai_analysis "
    "ADD COLUMN IF NOT EXISTS content_indications TEXT[]",
]


def apply() -> None:
    with engine.begin() as conn:
        for stmt in _STATEMENTS:
            conn.execute(text(stmt))
    print(f"add_content_indication_column: applied {len(_STATEMENTS)} ALTER(s).")


if __name__ == "__main__":
    apply()

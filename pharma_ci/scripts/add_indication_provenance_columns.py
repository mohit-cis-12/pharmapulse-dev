"""Add indication_source / indication_confidence / feed_prior to article_ai_analysis.

Slice 1.4 — content-based indication assignment (D08 P056 S012): `indications`
is now assigned content-first (the validated content guess wins; the feed key is
only a fallback prior), so every analysis row carries provenance: how the
indication was decided (content | feed_prior | manual), with what confidence,
and which feed the article arrived on.

ALTER-in-place with IF NOT EXISTS guards (idempotent, same approach as
add_article_columns.py). On a fresh database create_all() already made the
columns, so this is a safe no-op.

Run with:  python scripts/add_indication_provenance_columns.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import text  # noqa: E402

from app.database import engine  # noqa: E402

# Tuple of (column DDL, index DDL-or-None). IF NOT EXISTS keeps re-runs idempotent.
_STATEMENTS = [
    (
        "ALTER TABLE article_ai_analysis ADD COLUMN IF NOT EXISTS "
        "indication_source VARCHAR(16) NOT NULL DEFAULT 'feed_prior'",
        None,
    ),
    (
        "ALTER TABLE article_ai_analysis ADD COLUMN IF NOT EXISTS "
        "indication_confidence DOUBLE PRECISION",
        None,
    ),
    (
        "ALTER TABLE article_ai_analysis ADD COLUMN IF NOT EXISTS "
        "feed_prior VARCHAR(32)",
        None,
    ),
]


def apply() -> None:
    """Run the ALTER statements; report what was applied."""
    with engine.begin() as conn:
        for alter, index in _STATEMENTS:
            conn.execute(text(alter))
            if index:
                conn.execute(text(index))
    print(f"add_indication_provenance_columns: applied {len(_STATEMENTS)} ALTERs.")


if __name__ == "__main__":
    apply()

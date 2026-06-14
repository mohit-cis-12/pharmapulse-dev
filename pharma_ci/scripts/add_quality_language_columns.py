"""Phase 0 (scaling plan) — ALTER feed_quality_scorecard: language coverage (r2-routing).

Adds the non-English coverage signals to the per-feed scorecard so a feed's
foreign-language blind spot is visible: ``n_nonenglish_seen`` /
``n_nonenglish_unread`` / ``coverage_language``.

Idempotent ADD COLUMN IF NOT EXISTS via ``engine.begin()``.

DDL source of truth: MASTER-SCHEMA.md §2 (add_quality_language_columns.py) /
r2-routing-quality.md:446-450.

Run with:  python scripts/add_quality_language_columns.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import text  # noqa: E402

from app.database import engine  # noqa: E402

_STATEMENTS = [
    "ALTER TABLE feed_quality_scorecard ADD COLUMN IF NOT EXISTS n_nonenglish_seen   INT",
    "ALTER TABLE feed_quality_scorecard ADD COLUMN IF NOT EXISTS n_nonenglish_unread INT",
    "ALTER TABLE feed_quality_scorecard ADD COLUMN IF NOT EXISTS coverage_language   VARCHAR(16)",
]


def apply() -> None:
    with engine.begin() as conn:
        for stmt in _STATEMENTS:
            conn.execute(text(stmt))
    print(f"add_quality_language_columns: applied {len(_STATEMENTS)} ALTER(s).")


if __name__ == "__main__":
    apply()

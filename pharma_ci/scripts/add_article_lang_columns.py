"""Phase 0 (scaling plan) — ALTER articles: language columns (r2-routing).

Multi-locale support: ``detected_lang`` records the article's detected language
and ``cleaned_text_en`` holds the English translation/normalization the router
and judge read so non-English coverage is measurable per feed.

Idempotent ADD COLUMN IF NOT EXISTS via ``engine.begin()``.

DDL source of truth: MASTER-SCHEMA.md §2 (add_article_lang_columns.py) /
r2-routing-quality.md:436-437.

Run with:  python scripts/add_article_lang_columns.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import text  # noqa: E402

from app.database import engine  # noqa: E402

_STATEMENTS = [
    "ALTER TABLE articles ADD COLUMN IF NOT EXISTS detected_lang   VARCHAR(8)",
    "ALTER TABLE articles ADD COLUMN IF NOT EXISTS cleaned_text_en TEXT",
]


def apply() -> None:
    with engine.begin() as conn:
        for stmt in _STATEMENTS:
            conn.execute(text(stmt))
    print(f"add_article_lang_columns: applied {len(_STATEMENTS)} ALTER(s).")


if __name__ == "__main__":
    apply()

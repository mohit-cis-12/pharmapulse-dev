"""Phase 0 (scaling plan) — ALTER article_embeddings: provenance columns (r3-embedding).

Records WHAT produced each embedding so a re-embed can detect drift and so the
content-trust seam (mechanism #6) can tie an embedding back to the exact prompt
+ input bytes: ``input_prompt_version`` and ``input_text_sha`` (sha256 of the
embedded text).

Idempotent ADD COLUMN IF NOT EXISTS via ``engine.begin()``.

DDL source of truth: MASTER-SCHEMA.md §2 (add_embedding_provenance_columns.py) /
r3-embedding-tail.md:399-400.

Run with:  python scripts/add_embedding_provenance_columns.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import text  # noqa: E402

from app.database import engine  # noqa: E402

_STATEMENTS = [
    "ALTER TABLE article_embeddings ADD COLUMN IF NOT EXISTS input_prompt_version VARCHAR(50)",
    "ALTER TABLE article_embeddings ADD COLUMN IF NOT EXISTS input_text_sha       CHAR(64)",
]


def apply() -> None:
    with engine.begin() as conn:
        for stmt in _STATEMENTS:
            conn.execute(text(stmt))
    print(f"add_embedding_provenance_columns: applied {len(_STATEMENTS)} ALTER(s).")


if __name__ == "__main__":
    apply()

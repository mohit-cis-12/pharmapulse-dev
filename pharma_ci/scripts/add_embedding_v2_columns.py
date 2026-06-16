"""Phase 0 (scaling plan) — ALTER article_embeddings: v2 embedding columns (r2-embedding).

The dual-space columns that make an embedding-model/dimension change a
non-destructive saga (M2.01/M2.02): the new-space vector lives in
``embedding_v2`` alongside the old vector during re-embed, ``model_dim`` records
the dimensionality, and ``model_name_v2`` the new model id — so semantic search
can fall forward to the new space window-first without dropping the old.

``embedding_v2`` is ``vector(2000)`` (pgvector; the extension is already enabled
by the base schema). Idempotent ADD COLUMN IF NOT EXISTS via ``engine.begin()``.

DDL source of truth: MASTER-SCHEMA.md §2 (add_embedding_v2_columns.py) /
r2-embedding-workstream.md:44,60-61.

Run with:  python scripts/add_embedding_v2_columns.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import text  # noqa: E402

from app.database import engine  # noqa: E402

_STATEMENTS = [
    "ALTER TABLE article_embeddings ADD COLUMN IF NOT EXISTS model_dim     INTEGER",
    "ALTER TABLE article_embeddings ADD COLUMN IF NOT EXISTS embedding_v2  vector(2000)",
    "ALTER TABLE article_embeddings ADD COLUMN IF NOT EXISTS model_name_v2 VARCHAR(100)",
]


def apply() -> None:
    with engine.begin() as conn:
        for stmt in _STATEMENTS:
            conn.execute(text(stmt))
    print(f"add_embedding_v2_columns: applied {len(_STATEMENTS)} ALTER(s).")


if __name__ == "__main__":
    apply()

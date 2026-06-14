"""Phase 0 (scaling plan) — ALTER ontology_terms: obsoletion columns (r3-embedding).

Supports MONDO term obsoletion/re-parenting without losing history:
``replaced_by_term_id`` points an obsoleted term at its successor and
``obsoleted_at`` stamps when — so N1.03 MONDO-obsoletion maps an old indication
term to its replacement via the alias seam, never destructively.

Idempotent ADD COLUMN IF NOT EXISTS via ``engine.begin()``.

DDL source of truth: MASTER-SCHEMA.md §2 (add_ontology_obsoletion_columns.py) /
r3-embedding-tail.md:467-468.

Run with:  python scripts/add_ontology_obsoletion_columns.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import text  # noqa: E402

from app.database import engine  # noqa: E402

_STATEMENTS = [
    "ALTER TABLE ontology_terms ADD COLUMN IF NOT EXISTS replaced_by_term_id UUID",
    "ALTER TABLE ontology_terms ADD COLUMN IF NOT EXISTS obsoleted_at        TIMESTAMPTZ",
    "CREATE INDEX IF NOT EXISTS ix_ontology_terms_replaced_by ON ontology_terms (replaced_by_term_id)",
]


def apply() -> None:
    with engine.begin() as conn:
        for stmt in _STATEMENTS:
            conn.execute(text(stmt))
    print(f"add_ontology_obsoletion_columns: applied {len(_STATEMENTS)} statement(s).")


if __name__ == "__main__":
    apply()

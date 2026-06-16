"""Phase 0 (scaling plan) — ALTER article_ai_analysis: content_indications_proposed (R10-G03).

The PROPOSE staging column at the heart of mechanism #2 / R9-AUTHORITY. The bulk
re-tag writes THIS column (PROPOSE), the rule-matcher PROMOTES to ``article_feeds``,
and the N1.05 reconciler DERIVEs the live ``content_indications`` array — so the
re-tag NEVER writes the live array directly. Type ``TEXT[]`` (= ``ARRAY(String)``,
mirroring the live ``content_indications``); GIN-indexed for array membership.

Idempotent ADD COLUMN IF NOT EXISTS via ``engine.begin()``.

DDL source of truth: MASTER-SCHEMA.md §2 (R10-G03) / r4-fleet-coordinator.md §2c.

Run with:  python scripts/add_content_indications_proposed_column.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import text  # noqa: E402

from app.database import engine  # noqa: E402

_STATEMENTS = [
    "ALTER TABLE article_ai_analysis ADD COLUMN IF NOT EXISTS content_indications_proposed TEXT[] NULL",
    "CREATE INDEX IF NOT EXISTS ix_aia_content_indications_proposed "
    "ON article_ai_analysis USING GIN (content_indications_proposed)",
]


def apply() -> None:
    with engine.begin() as conn:
        for stmt in _STATEMENTS:
            conn.execute(text(stmt))
    print(f"add_content_indications_proposed_column: applied {len(_STATEMENTS)} statement(s).")


if __name__ == "__main__":
    apply()

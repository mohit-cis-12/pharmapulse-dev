"""Phase 0 (scaling plan) — ALTER source_feeds: link-metadata columns (D3).

Reconciles the P0-B1 base DDL with the P2-A1 read items by folding in the
per-link columns P2 reads (``WHERE enabled``, per-feed priority/keyword-group
overrides):
  - enabled                pause a single source->feed link without deleting it
  - priority_override      per-link priority bucket
  - keyword_group_override per-link keyword group selector

Idempotent ``ADD COLUMN IF NOT EXISTS`` via ``engine.begin()``.

DDL source of truth: MASTER-SCHEMA.md §2 (add_source_feeds_link_columns.py) /
r9-buildorder-supersession.md §3 (D3).

Run with:  python scripts/add_source_feeds_link_columns.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import text  # noqa: E402

from app.database import engine  # noqa: E402

_STATEMENTS = [
    "ALTER TABLE source_feeds ADD COLUMN IF NOT EXISTS enabled                BOOLEAN NOT NULL DEFAULT true",
    "ALTER TABLE source_feeds ADD COLUMN IF NOT EXISTS priority_override      VARCHAR(16)",
    "ALTER TABLE source_feeds ADD COLUMN IF NOT EXISTS keyword_group_override INTEGER",
]


def apply() -> None:
    with engine.begin() as conn:
        for stmt in _STATEMENTS:
            conn.execute(text(stmt))
    print(f"add_source_feeds_link_columns: applied {len(_STATEMENTS)} ALTER(s).")


if __name__ == "__main__":
    apply()

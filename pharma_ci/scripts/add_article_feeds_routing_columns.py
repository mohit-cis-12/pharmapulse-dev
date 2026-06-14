"""Phase 0 (scaling plan) — ALTER article_feeds: routing columns (D3).

Reconciles the P0-B2 base DDL with the P2-A2 read items by folding in the
content-routing provenance columns:
  - routing_basis     how the article reached this feed (keyword / dedup / backfill)
  - keyword_priority  priority bucket of the matching rule
  - keyword_group     keyword group of the matching rule
  - matched_rule_id   logical ref to the keyword rule that matched (provenance)

Idempotent ``ADD COLUMN IF NOT EXISTS`` via ``engine.begin()``.

DDL source of truth: MASTER-SCHEMA.md §2 (add_article_feeds_routing_columns.py)
/ r3-judge-quality.md:313 / r9-buildorder-supersession.md §3 (D3).

Run with:  python scripts/add_article_feeds_routing_columns.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import text  # noqa: E402

from app.database import engine  # noqa: E402

_STATEMENTS = [
    "ALTER TABLE article_feeds ADD COLUMN IF NOT EXISTS routing_basis    VARCHAR(16)",
    "ALTER TABLE article_feeds ADD COLUMN IF NOT EXISTS keyword_priority VARCHAR(16)",
    "ALTER TABLE article_feeds ADD COLUMN IF NOT EXISTS keyword_group    INTEGER",
    "ALTER TABLE article_feeds ADD COLUMN IF NOT EXISTS matched_rule_id  UUID",
]


def apply() -> None:
    with engine.begin() as conn:
        for stmt in _STATEMENTS:
            conn.execute(text(stmt))
    print(f"add_article_feeds_routing_columns: applied {len(_STATEMENTS)} ALTER(s).")


if __name__ == "__main__":
    apply()

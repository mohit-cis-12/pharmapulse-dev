"""Phase 0 (scaling plan) — ALTER feed_gold_label: tenant re-key (M4.04; R8-S7).

Tenant-scopes the gold labels so tenant A and tenant B can hold DIFFERENT
judgments on the same (feed, article) without colliding — and A can never read
B's rows (the label-list endpoint scopes by the requester's tenant). ``tenant_id``
NULL = a platform-global label (today's single-team behavior).

The old corpus-wide uniques are dropped and replaced by tenant-scoped partial
unique indexes:
  - DROP feed_gold_label_feed_key_article_id_key   (the M4.04 article-path drop)
  - DROP feed_gold_label_feed_key_nct_id_key        (R8-S7: the nct-path drop the
    source left half-fixed — without it cross-tenant TRIAL labels stay
    first-writer-wins)
  - uq_gold_label_tenant_article ON (tenant_id, feed_key, article_id) WHERE article_id IS NOT NULL
  - uq_gold_label_tenant_nct     ON (tenant_id, feed_key, nct_id)     WHERE nct_id IS NOT NULL

Idempotent (ADD COLUMN IF NOT EXISTS / DROP CONSTRAINT IF EXISTS /
CREATE UNIQUE INDEX IF NOT EXISTS) via ``engine.begin()``.

DDL source of truth: MASTER-SCHEMA.md §2 (add_gold_label_tenant.py) /
r3-rbac-graph-dr.md:305-313 + R8-S7.

Run with:  python scripts/add_gold_label_tenant.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import text  # noqa: E402

from app.database import engine  # noqa: E402

_STATEMENTS = [
    # tenant_id NULL = platform-global label
    "ALTER TABLE feed_gold_label ADD COLUMN IF NOT EXISTS tenant_id UUID NULL",
    "ALTER TABLE feed_gold_label DROP CONSTRAINT IF EXISTS feed_gold_label_feed_key_article_id_key",
    # R8-S7: drop the nct-path corpus-wide unique too (was left half-fixed)
    "ALTER TABLE feed_gold_label DROP CONSTRAINT IF EXISTS feed_gold_label_feed_key_nct_id_key",
    "CREATE UNIQUE INDEX IF NOT EXISTS uq_gold_label_tenant_article "
    "ON feed_gold_label (tenant_id, feed_key, article_id) WHERE article_id IS NOT NULL",
    "CREATE UNIQUE INDEX IF NOT EXISTS uq_gold_label_tenant_nct "
    "ON feed_gold_label (tenant_id, feed_key, nct_id) WHERE nct_id IS NOT NULL",
]


def apply() -> None:
    with engine.begin() as conn:
        for stmt in _STATEMENTS:
            conn.execute(text(stmt))
    print(f"add_gold_label_tenant: applied {len(_STATEMENTS)} statement(s).")


if __name__ == "__main__":
    apply()

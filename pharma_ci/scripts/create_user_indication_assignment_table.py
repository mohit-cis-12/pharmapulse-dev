"""Phase 0 (scaling plan) — create ``user_indication_assignment`` (P0-C1).

The per-indication RBAC + recipient table the entitlement design builds on. One
table, two consumers:
  - recipient delivery (``role='recipient'``, ``channel='to'|'bcc'``) — preserves
    the hidden-recipient semantics from the legacy ``feed_recipients.hidden`` flag
  - access entitlement (``role='analyst'|'viewer'|'owner'``) — scopes who may read
    an indication, read by the mechanism-#1 scope helpers

Both FK parents exist by now: ``users`` (base) and ``therapy_areas`` (seeded by
P0-A1). The read-path enforcement is P1/P3 work; Phase 0 only creates the table.

DDL source of truth: part-0-phase-0.md §P0-C1 / MASTER-SCHEMA.md §1.1.

Run with:  python scripts/create_user_indication_assignment_table.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import text  # noqa: E402

from app.database import engine  # noqa: E402

_STATEMENTS = [
    """
    CREATE TABLE IF NOT EXISTS user_indication_assignment (
        id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
        user_id     UUID        NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        indication  VARCHAR(32) NOT NULL REFERENCES therapy_areas(key) ON DELETE CASCADE,
        role        VARCHAR(32) NOT NULL DEFAULT 'recipient',   -- recipient | owner | analyst | viewer
        channel     VARCHAR(16) NULL,                           -- to | bcc (delivery); null = access-only
        created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
        UNIQUE (user_id, indication, role, channel)
    )
    """,
    "CREATE INDEX IF NOT EXISTS ix_uia_user ON user_indication_assignment (user_id)",
    "CREATE INDEX IF NOT EXISTS ix_uia_ind  ON user_indication_assignment (indication)",
]


def apply() -> None:
    with engine.begin() as conn:
        for stmt in _STATEMENTS:
            conn.execute(text(stmt))
    print("create_user_indication_assignment_table: ensured user_indication_assignment exists (+2 indexes).")


if __name__ == "__main__":
    apply()

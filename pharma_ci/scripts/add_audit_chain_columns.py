"""Phase 0 (scaling plan) — ALTER admin_audit_log: hash-chain columns (M4.03; mechanism #4).

Turns the plain-append audit log into a tamper-evident hash chain: each row gets
a monotonic ``seq``, the ``prev_hash`` of the preceding row, and its own
``row_hash`` — so every entitlement-bearing write is hash-chained and a tampered
or deleted row is detectable out-of-band (mechanism #4). The ``uq_audit_seq``
unique on ``seq`` enforces one row per sequence number.

``admin_audit_log`` is a base shell created by the init shells (D8); this is its
hash-chain ALTER. Idempotent ADD COLUMN IF NOT EXISTS via ``engine.begin()``.

DDL source of truth: MASTER-SCHEMA.md §2 (add_audit_chain_columns.py) /
r3-rbac-graph-dr.md:231-234.

Run with:  python scripts/add_audit_chain_columns.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import text  # noqa: E402

from app.database import engine  # noqa: E402

_STATEMENTS = [
    "ALTER TABLE admin_audit_log ADD COLUMN IF NOT EXISTS seq       BIGINT",
    "ALTER TABLE admin_audit_log ADD COLUMN IF NOT EXISTS prev_hash CHAR(64)",
    "ALTER TABLE admin_audit_log ADD COLUMN IF NOT EXISTS row_hash  CHAR(64)",
    "CREATE UNIQUE INDEX IF NOT EXISTS uq_audit_seq ON admin_audit_log (seq)",
]


def apply() -> None:
    with engine.begin() as conn:
        for stmt in _STATEMENTS:
            conn.execute(text(stmt))
    print(f"add_audit_chain_columns: applied {len(_STATEMENTS)} statement(s).")


if __name__ == "__main__":
    apply()

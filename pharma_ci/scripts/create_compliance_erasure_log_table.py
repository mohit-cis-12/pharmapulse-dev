"""Phase 0 (scaling plan) — create ``compliance_erasure_log`` (R8-S1; N4.01/M4.02).

The GDPR erasure tombstone written by ``erase_subject``; the restore-runbook
replay (M4.02) reads it. It carries **NO PII** — only the subject-id hash, the
legal ref, and the redacted-surface count. ``subject_id`` FKs ``pii_subjects.id``
(``ON DELETE SET NULL`` so the tombstone survives the subject's deletion), so
``pii_subjects`` MUST exist first. One of the five no-DDL tables (R8-S1).

DDL source of truth: MASTER-SCHEMA.md §1.2 (R8-S1) / r2-rbac-compliance-dr.md:82,95.

Run with:  python scripts/create_compliance_erasure_log_table.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import text  # noqa: E402

from app.database import engine  # noqa: E402

_STATEMENTS = [
    """
    CREATE TABLE IF NOT EXISTS compliance_erasure_log (
        id               UUID PRIMARY KEY DEFAULT gen_random_uuid(),
        subject_id       UUID         NULL REFERENCES pii_subjects(id) ON DELETE SET NULL,
        subject_key_hash CHAR(64)     NOT NULL,                  -- sha256(normalized subject key) — NOT the name
        legal_ref        VARCHAR(128) NOT NULL,                  -- DSAR/ticket id
        surfaces_count   INTEGER      NOT NULL DEFAULT 0,        -- # of redacted surfaces (no PII)
        chain_seq        BIGINT       NULL,                      -- M4.03 hash-chain seq of the erasure event
        completed_at     TIMESTAMPTZ  NOT NULL DEFAULT now()
    )
    """,
    "CREATE INDEX IF NOT EXISTS ix_cel_subject ON compliance_erasure_log (subject_id)",
]


def apply() -> None:
    with engine.begin() as conn:
        for stmt in _STATEMENTS:
            conn.execute(text(stmt))
    print("create_compliance_erasure_log_table: ensured compliance_erasure_log exists (+1 index).")


if __name__ == "__main__":
    apply()

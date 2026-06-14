"""Phase 0 (scaling plan) — create ``pii_subjects`` + ``pii_subject_mentions`` (N4.01).

The GDPR/PII substrate: ``pii_subjects`` is the subject registry (with an
``erased_at`` standing-suppression flag, K3.15) and ``pii_subject_mentions``
indexes every surface a subject appears on (article text, AI analysis, embedding,
kg node, object store) so an erasure can find and redact them all. ``pii_subjects``
is the **parent** of ``compliance_erasure_log.subject_id``, so it must be created
before that table.

DDL source of truth: MASTER-SCHEMA.md §1.3 / r2-rbac-compliance-dr.md:44,53.

Run with:  python scripts/create_pii_tables.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import text  # noqa: E402

from app.database import engine  # noqa: E402

_STATEMENTS = [
    """
    CREATE TABLE IF NOT EXISTS pii_subjects (
        id           UUID PRIMARY KEY DEFAULT gen_random_uuid(),
        subject_key  VARCHAR(256) NOT NULL,
        subject_type VARCHAR(32)  NOT NULL,                      -- person|author|contact
        erased_at    TIMESTAMPTZ  NULL,
        legal_ref    VARCHAR(128) NULL,
        UNIQUE (subject_key, subject_type)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS pii_subject_mentions (
        subject_id UUID        NOT NULL REFERENCES pii_subjects(id) ON DELETE CASCADE,
        surface    VARCHAR(32) NOT NULL,                         -- article_text|ai_analysis|embedding|kg_node|object_store
        row_id     UUID        NOT NULL,                         -- the article_id / kg_node id / embedding id (UUID)
        aux        VARCHAR(512) NULL,
        PRIMARY KEY (subject_id, surface, row_id)
    )
    """,
    "CREATE INDEX IF NOT EXISTS ix_pii_mentions_subject ON pii_subject_mentions (subject_id)",
]


def apply() -> None:
    with engine.begin() as conn:
        for stmt in _STATEMENTS:
            conn.execute(text(stmt))
    print("create_pii_tables: ensured pii_subjects, pii_subject_mentions exist (+1 index).")


if __name__ == "__main__":
    apply()

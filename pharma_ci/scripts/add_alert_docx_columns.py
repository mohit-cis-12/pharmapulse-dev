"""Add skill_id / docx_* / pdf_* columns to article_alert_outputs.

The skills runtime (skills/<id>/) renders the branded deliverable for an article —
a ``.docx`` and, for the Stemline family, a ``.pdf`` beside it — and stores both in
MinIO. These columns record which skill produced the current output and where each
file lives. ALTER TABLE with IF NOT EXISTS guards — idempotent and safe to re-run on
every ``docker compose up``.

Run with:  python scripts/add_alert_docx_columns.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import text  # noqa: E402

from app.database import engine  # noqa: E402

_STATEMENTS = [
    "ALTER TABLE article_alert_outputs ADD COLUMN IF NOT EXISTS skill_id VARCHAR(64)",
    "ALTER TABLE article_alert_outputs ADD COLUMN IF NOT EXISTS docx_object_key VARCHAR(512)",
    "ALTER TABLE article_alert_outputs ADD COLUMN IF NOT EXISTS docx_filename VARCHAR(256)",
    "ALTER TABLE article_alert_outputs ADD COLUMN IF NOT EXISTS pdf_object_key VARCHAR(512)",
    "ALTER TABLE article_alert_outputs ADD COLUMN IF NOT EXISTS pdf_filename VARCHAR(256)",
]


def apply() -> None:
    with engine.begin() as conn:
        for stmt in _STATEMENTS:
            conn.execute(text(stmt))
    print(f"add_alert_docx_columns: applied {len(_STATEMENTS)} ALTERs.")


if __name__ == "__main__":
    apply()

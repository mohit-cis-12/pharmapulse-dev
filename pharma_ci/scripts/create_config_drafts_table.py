"""P5-B (scaling) — create ``config_drafts`` (the onboarding draft store, never auto-published).

Onboarding GENERATES config (competition groups from sponsor data = B1; synonyms/keywords/competitors
from one LLM call = B2; CT.gov query = B4) and lands every piece here as ``status='draft'`` with its
confidence + provenance. NOTHING reaches a live feed table until an analyst approves it in the Wizard
review (B5). One row per (indication, kind, generated-item); approve promotes it to its live table,
reject discards.

Idempotent raw DDL (``CREATE TABLE IF NOT EXISTS``). ``indication_key`` FKs ``therapy_areas(key)``
ON DELETE CASCADE so a discarded onboarding's drafts vanish with it.

DDL source of truth: part-5.md §B2 (config_drafts).

Run with:  python scripts/create_config_drafts_table.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import text  # noqa: E402

from app.database import engine  # noqa: E402

_STATEMENTS = [
    """
    CREATE TABLE IF NOT EXISTS config_drafts (
        id             UUID         PRIMARY KEY DEFAULT gen_random_uuid(),
        indication_key VARCHAR(32)  NOT NULL REFERENCES therapy_areas(key) ON DELETE CASCADE,
        kind           VARCHAR(32)  NOT NULL,   -- competition_groups | keyword_rules | synonyms | ct_gov_query | …
        payload        JSONB        NOT NULL DEFAULT '{}'::jsonb,
        status         VARCHAR(16)  NOT NULL DEFAULT 'draft',  -- draft | approved | rejected
        confidence     DOUBLE PRECISION NULL,
        provenance     VARCHAR(64)  NULL,       -- e.g. 'sponsor_data' (B1) | 'llm' (B2) | 'mondo'
        created_by     VARCHAR(320) NULL,
        created_at     TIMESTAMPTZ  NOT NULL DEFAULT now()
    )
    """,
    "CREATE INDEX IF NOT EXISTS ix_config_drafts_ind_status "
    "ON config_drafts (indication_key, status)",
]


def apply() -> None:
    with engine.begin() as conn:
        for stmt in _STATEMENTS:
            conn.execute(text(stmt))
    print("create_config_drafts_table: ensured config_drafts exists (+1 index).")


if __name__ == "__main__":
    apply()

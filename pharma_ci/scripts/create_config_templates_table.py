"""Phase 0 (scaling plan) — create ``config_templates`` (P0-A0).

The disease-class config-template table: a feed/indication inherits a class
default config and stores only its **overrides** (P3 templating). It is the
parent of ``therapy_areas.config_template_key`` (added by
``add_therapy_area_scaling_columns.py``) and the class-key spine the judge /
calibration quality tables reference, so it must be created **before** P0-A2.

Idempotent raw DDL (``CREATE TABLE IF NOT EXISTS``) executed via
``engine.begin()`` — same approach as ``add_feed_phase0_columns.py``; safe to
re-run on every ``docker compose up``.

DDL source of truth: MASTER-SCHEMA.md §1.3 / part-0-phase-0.md §P0-A0.

Run with:  python scripts/create_config_templates_table.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import text  # noqa: E402

from app.database import engine  # noqa: E402

_STATEMENTS = [
    """
    CREATE TABLE IF NOT EXISTS config_templates (
        class_key         VARCHAR(64)  PRIMARY KEY,                 -- e.g. 'liver_metabolic', 'oncology_solid'
        parent_class_key  VARCHAR(64)  NULL REFERENCES config_templates(class_key) ON DELETE SET NULL,
        label             VARCHAR(255) NOT NULL,
        payload           JSONB        NOT NULL DEFAULT '{}'::jsonb,  -- the inheritable defaults (P3)
        version           INTEGER      NOT NULL DEFAULT 1,
        created_at        TIMESTAMPTZ  NOT NULL DEFAULT now(),
        updated_at        TIMESTAMPTZ  NULL
    )
    """,
]


def apply() -> None:
    with engine.begin() as conn:
        for stmt in _STATEMENTS:
            conn.execute(text(stmt))
    print("create_config_templates_table: ensured config_templates exists.")


if __name__ == "__main__":
    apply()

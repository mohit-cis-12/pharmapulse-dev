"""Phase 0 (scaling plan) — add ``config_templates.is_default`` (R8-G6 / D6).

Reconciles the P0-A0 table (which owns ``config_templates``) with the part-3
P3-A1 ORM model that would otherwise ``create_all`` a divergent column set and
silently no-op (``is_default`` never landing on the physical table). Adding the
column here, at table-creation time, is the single-owner fix. ``is_default``
marks the fallback class template used when an indication maps to no class.

Idempotent ``ADD COLUMN IF NOT EXISTS`` via ``engine.begin()``.

DDL source of truth: MASTER-SCHEMA.md §2 (add_config_template_is_default.py).

Run with:  python scripts/add_config_template_is_default.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import text  # noqa: E402

from app.database import engine  # noqa: E402

_STATEMENTS = [
    "ALTER TABLE config_templates ADD COLUMN IF NOT EXISTS is_default BOOLEAN NOT NULL DEFAULT false",
]


def apply() -> None:
    with engine.begin() as conn:
        for stmt in _STATEMENTS:
            conn.execute(text(stmt))
    print(f"add_config_template_is_default: applied {len(_STATEMENTS)} ALTER(s).")


if __name__ == "__main__":
    apply()

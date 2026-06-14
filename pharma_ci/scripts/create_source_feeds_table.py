"""Phase 0 (scaling plan) — create ``source_feeds`` (P0-B1).

The N:M join that replaces the 1:1 source->feed binding: one centrally-cataloged
source can feed many indications, and one indication draws from many sources.
This is the table the centralized source pool (P2) and the onboarding wizard's
source-selection step write.

``feed_key`` FKs ``therapy_areas.key`` (seeded by P0-A1); ``source_id`` FKs the
base ``sources`` table. ``ON DELETE CASCADE`` on ``feed_key`` is safe because
``key`` is immutable (no ``ON UPDATE`` needed). The link-metadata columns
(``enabled``/``priority_override``/``keyword_group_override``) are added by
``add_source_feeds_link_columns.py`` to reconcile the P0-B1 vs P2-A1 shapes.

DDL source of truth: part-0-phase-0.md §P0-B1 / MASTER-SCHEMA.md §1.1.

Run with:  python scripts/create_source_feeds_table.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import text  # noqa: E402

from app.database import engine  # noqa: E402

_STATEMENTS = [
    """
    CREATE TABLE IF NOT EXISTS source_feeds (
        id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
        source_id   UUID        NOT NULL REFERENCES sources(id) ON DELETE CASCADE,
        feed_key    VARCHAR(32) NOT NULL REFERENCES therapy_areas(key) ON DELETE CASCADE,
        assigned_by UUID        NULL,                       -- user_id, logical ref (audit)
        created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
        UNIQUE (source_id, feed_key)
    )
    """,
]


def apply() -> None:
    with engine.begin() as conn:
        for stmt in _STATEMENTS:
            conn.execute(text(stmt))
    print("create_source_feeds_table: ensured source_feeds exists.")


if __name__ == "__main__":
    apply()

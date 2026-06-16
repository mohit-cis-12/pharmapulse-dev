"""Phase 0 (scaling plan) — create ``company_web_presence`` (G13; source discovery).

The resolved newsroom/IR/homepage URLs per canonical company — the seam the
onboarding wizard's auto-source-discovery writes when standing up a new
indication's competitor sources. ``canonical_id`` is a logical ref to
``canonical_entities.id``. ``UNIQUE(sponsor_norm)`` dedups by normalized name.

DDL source of truth: MASTER-SCHEMA.md §1.3 / r1-coverage-quality.md:141.

Run with:  python scripts/create_source_discovery_tables.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import text  # noqa: E402

from app.database import engine  # noqa: E402

_STATEMENTS = [
    """
    CREATE TABLE IF NOT EXISTS company_web_presence (
        id                UUID PRIMARY KEY DEFAULT gen_random_uuid(),
        canonical_id      UUID         NOT NULL,                 -- logical -> canonical_entities.id
        sponsor_norm      VARCHAR(512) NOT NULL,
        homepage_url      VARCHAR(2048),
        newsroom_url      VARCHAR(2048),
        ir_url            VARCHAR(2048),
        resolution_method VARCHAR(32),
        confidence        FLOAT,
        status            VARCHAR(16) DEFAULT 'proposed',
        last_checked_at   TIMESTAMPTZ,
        UNIQUE (sponsor_norm)
    )
    """,
]


def apply() -> None:
    with engine.begin() as conn:
        for stmt in _STATEMENTS:
            conn.execute(text(stmt))
    print("create_source_discovery_tables: ensured company_web_presence exists.")


if __name__ == "__main__":
    apply()

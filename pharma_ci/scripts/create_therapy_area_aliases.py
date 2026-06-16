"""Phase 0 (scaling plan) — create ``therapy_area_aliases`` (P0-A9 / G4, split from P1-A7).

The seam that makes rename/merge a **metadata op, not a corpus re-stamp**. The
old/aliased key is recorded here and ``resolve_indication_key()`` maps it to the
surviving therapy area — so a rename is an alias insert + a one-row label flip,
with ZERO rewrite of ``LandscapeTrial.indication`` / the membership arrays /
recipients. Rename/merge (G4), N4.06 merge-before-delete, and N1.03 MONDO
obsoletion all INSERT here.

Must exist **before** any key-FK consumer wires rename, and before P2-A7 wires
``trial_indications`` (r1-data-integrity.md:442 "G4 before G3 wires its FK").
``resolve_indication_key()`` (the accessor that reads this table) lands in the
P1-A2 single registry accessor; Phase 0 creates the table only.

DDL source of truth: MASTER-SCHEMA.md §1.3 / r1-data-integrity.md:393.

Run with:  python scripts/create_therapy_area_aliases.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import text  # noqa: E402

from app.database import engine  # noqa: E402

_STATEMENTS = [
    """
    CREATE TABLE IF NOT EXISTS therapy_area_aliases (
        id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
        alias_key       VARCHAR(32) NOT NULL,                  -- the OLD/aliased indication key
        therapy_area_id UUID        NOT NULL REFERENCES therapy_areas(id) ON DELETE CASCADE,
        kind            VARCHAR(24) NOT NULL DEFAULT 'rename',  -- rename | merge | mondo_obsoletion
        created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
        UNIQUE (alias_key)
    )
    """,
    "CREATE INDEX IF NOT EXISTS ix_ta_aliases_ta ON therapy_area_aliases (therapy_area_id)",
]


def apply() -> None:
    with engine.begin() as conn:
        for stmt in _STATEMENTS:
            conn.execute(text(stmt))
    print("create_therapy_area_aliases: ensured therapy_area_aliases exists (+1 index).")


if __name__ == "__main__":
    apply()

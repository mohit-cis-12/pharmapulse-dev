"""Phase 0 (scaling plan) — ALTER therapy_areas: routing/discriminator columns.

Adds the content-routing + multi-locale + discriminator columns the P2 router
and P3 judge read to separate sibling indications that share a parent class
(e.g. distinguishing two liver-metabolic indications by discriminator terms):
  - parent_key                self-FK -> therapy_areas.key (the class rollup)
  - discriminator_terms       JSONB — terms that separate this indication from siblings
  - locales                   JSONB — per-indication language/region scoping
  - discriminator_status      the discriminator's calibration state
  - discriminator_separability  measured separability score

The self-FK ``parent_key -> therapy_areas.key`` is added via a ``pg_constraint``
guard. Idempotent ``ADD COLUMN IF NOT EXISTS`` via ``engine.begin()``.

DDL source of truth: MASTER-SCHEMA.md §2 (add_therapy_area_routing_columns.py)
/ r2-routing-quality.md:331-333,410 / r3-judge-quality.md:474-476.

Run with:  python scripts/add_therapy_area_routing_columns.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import text  # noqa: E402

from app.database import engine  # noqa: E402

_STATEMENTS = [
    "ALTER TABLE therapy_areas ADD COLUMN IF NOT EXISTS parent_key                 VARCHAR(32) NULL",
    "ALTER TABLE therapy_areas ADD COLUMN IF NOT EXISTS discriminator_terms        JSONB       NULL",
    "ALTER TABLE therapy_areas ADD COLUMN IF NOT EXISTS locales                    JSONB       NULL",
    "ALTER TABLE therapy_areas ADD COLUMN IF NOT EXISTS discriminator_status       VARCHAR(24) NULL",
    "ALTER TABLE therapy_areas ADD COLUMN IF NOT EXISTS discriminator_separability FLOAT       NULL",
    """
    DO $$ BEGIN
      IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'fk_ta_parent_key') THEN
        ALTER TABLE therapy_areas ADD CONSTRAINT fk_ta_parent_key
          FOREIGN KEY (parent_key) REFERENCES therapy_areas(key) ON DELETE SET NULL;
      END IF;
    END $$;
    """,
]


def apply() -> None:
    with engine.begin() as conn:
        for stmt in _STATEMENTS:
            conn.execute(text(stmt))
    print(f"add_therapy_area_routing_columns: applied {len(_STATEMENTS)} statement(s).")


if __name__ == "__main__":
    apply()

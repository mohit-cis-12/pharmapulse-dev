"""Phase 0 (scaling plan) — ALTER therapy_areas: scaling columns (P0-A2).

Adds the six columns the scale-out engine reads on every cadence decision and
the onboarding wizard writes:
  - activity_tier      hot|standard|longtail|paused — governs every cadence
  - onboarding_status  the onboarding state machine (orthogonal to ``status``)
  - last_synced_at     health/visibility (never silent)
  - ontology_term_id   FK -> ontology_terms.id (the registry<->ontology bridge)
  - keyword_terms      per-indication keyword seed terms
  - config_template_key FK -> config_templates.class_key (the inherited class)

FKs are added via a ``DO $$ … pg_constraint … $$`` guard because
``ADD CONSTRAINT IF NOT EXISTS`` is unavailable for constraints pre-PG16. No
``ON UPDATE CASCADE`` is set on any FK — ``key`` is the immutable join token
(rename is an alias insert, never a key mutation; see the G4 note,
part-0-phase-0.md:208).

Runs AFTER ``seed_therapy_areas.py`` (rows exist) and AFTER
``create_config_templates_table.py`` (the FK parent). ``ontology_terms`` is a
base table created by the init shells; the column is NULLable so there is no
parent-row dependency.

DDL source of truth: part-0-phase-0.md §P0-A2 / MASTER-SCHEMA.md §2.

Run with:  python scripts/add_therapy_area_scaling_columns.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import text  # noqa: E402

from app.database import engine  # noqa: E402

_STATEMENTS = [
    "ALTER TABLE therapy_areas ADD COLUMN IF NOT EXISTS activity_tier       VARCHAR(16)  NOT NULL DEFAULT 'standard'",
    "ALTER TABLE therapy_areas ADD COLUMN IF NOT EXISTS onboarding_status   VARCHAR(16)  NOT NULL DEFAULT 'active'",
    "ALTER TABLE therapy_areas ADD COLUMN IF NOT EXISTS last_synced_at      TIMESTAMPTZ  NULL",
    "ALTER TABLE therapy_areas ADD COLUMN IF NOT EXISTS ontology_term_id    UUID         NULL",
    "ALTER TABLE therapy_areas ADD COLUMN IF NOT EXISTS keyword_terms       TEXT[]       NULL",
    "ALTER TABLE therapy_areas ADD COLUMN IF NOT EXISTS config_template_key VARCHAR(64)  NULL",
    """
    DO $$ BEGIN
      IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'fk_ta_config_template') THEN
        ALTER TABLE therapy_areas ADD CONSTRAINT fk_ta_config_template
          FOREIGN KEY (config_template_key) REFERENCES config_templates(class_key) ON DELETE SET NULL;
      END IF;
      IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'fk_ta_ontology_term') THEN
        ALTER TABLE therapy_areas ADD CONSTRAINT fk_ta_ontology_term
          FOREIGN KEY (ontology_term_id) REFERENCES ontology_terms(id) ON DELETE SET NULL;
      END IF;
    END $$;
    """,
]


def apply() -> None:
    with engine.begin() as conn:
        for stmt in _STATEMENTS:
            conn.execute(text(stmt))
    print(f"add_therapy_area_scaling_columns: applied {len(_STATEMENTS)} statement(s).")


if __name__ == "__main__":
    apply()

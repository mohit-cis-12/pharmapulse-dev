"""P3-A6 (scaling) — ALTER config_templates: add ``ontology_term_id`` (the disease-class link).

A config-template CLASS (e.g. 'oncology-solid') represents a disease CLASS in the MONDO ontology.
Binding a class to its ontology term lets ``class_taxonomy.config_template_class_for`` map any
indication's ontology term to the nearest ancestor class that has a template — so onboarding #3,001
inherits the right class automatically from its MONDO position, no manual class assignment.

Additive, idempotent ALTER (``ADD COLUMN IF NOT EXISTS``) — per r9 §3 D6 the config_templates SCHEMA
is owned outside the ORM (P3-A1 never re-create_all's it); this is a Phase-0-style additive migration.
The actual class↔term bindings are seeded once the MONDO data is ingested (a deliberate op).

Run with:  python scripts/add_config_template_ontology_link.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import text  # noqa: E402

from app.database import engine  # noqa: E402

_STATEMENTS = [
    "ALTER TABLE config_templates ADD COLUMN IF NOT EXISTS ontology_term_id UUID",
    "CREATE INDEX IF NOT EXISTS ix_config_templates_ontology "
    "ON config_templates (ontology_term_id) WHERE ontology_term_id IS NOT NULL",
]


def apply() -> None:
    with engine.begin() as conn:
        for stmt in _STATEMENTS:
            conn.execute(text(stmt))
    print("add_config_template_ontology_link: ensured config_templates.ontology_term_id (+index).")


if __name__ == "__main__":
    apply()

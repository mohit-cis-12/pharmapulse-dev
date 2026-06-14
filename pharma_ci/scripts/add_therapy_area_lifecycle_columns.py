"""Phase 0 (scaling plan) — ALTER therapy_areas: lifecycle axis (D2, critical).

Adds the **lifecycle** axis — ``status`` ('active'|'deprecated') + ``deprecated_at``
— which is ORTHOGONAL to ``onboarding_status`` (the onboarding state machine).
Two distinct columns with two value domains; conflating them defeats the
mechanism-#3 fork-prevention guard, whose keystone partial-unique index keys on
``status = 'active'`` (NOT ``onboarding_status``). This is why this column is
critical and lands in Phase 0 — ``add_phase0_indexes.py`` builds the keystone
index over it.

Idempotent ``ADD COLUMN IF NOT EXISTS`` via ``engine.begin()``. Runs after
``add_therapy_area_scaling_columns.py``.

DDL source of truth: MASTER-SCHEMA.md §2 (add_therapy_area_lifecycle_columns.py)
/ r9-buildorder-supersession.md D2.

Run with:  python scripts/add_therapy_area_lifecycle_columns.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import text  # noqa: E402

from app.database import engine  # noqa: E402

_STATEMENTS = [
    "ALTER TABLE therapy_areas ADD COLUMN IF NOT EXISTS status        VARCHAR(16) NOT NULL DEFAULT 'active'",
    "ALTER TABLE therapy_areas ADD COLUMN IF NOT EXISTS deprecated_at TIMESTAMPTZ NULL",
]


def apply() -> None:
    with engine.begin() as conn:
        for stmt in _STATEMENTS:
            conn.execute(text(stmt))
    print(f"add_therapy_area_lifecycle_columns: applied {len(_STATEMENTS)} ALTER(s).")


if __name__ == "__main__":
    apply()

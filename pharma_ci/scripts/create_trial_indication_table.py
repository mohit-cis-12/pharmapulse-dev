"""Phase 0 (scaling plan) — create ``trial_indications`` (R10-G01; P0-E1 slot).

The **sole authority for trial<->indication** (R9-AUTHORITY). A live
write/read/delete target: ``_upsert_trial`` INSERTs links additively
(``ON CONFLICT (uq_trial_indication) DO NOTHING`` — basket-trial overlap safe);
the N1.01 hard-delete saga ``DELETE FROM trial_indications WHERE indication=:key``;
the N1.05 reconciler names it one of its three authoritative planes; the X4
decision derives ``InvestigatorProfile.indications`` from it. The single decisive
R10 omission — without it a clean bring-up hits ``UndefinedTable`` (42P01) on the
first ``_upsert_trial``/reconciler/saga call.

**Both refs are LOGICAL, not enforced FKs** (per r1-data:322): ``indication`` is
not a real FK to ``therapy_areas.key`` until the G4 alias decision settles
whether ``key`` is mutable; ``nct_id`` is logical for symmetry with the rest of
the intelligence tables. MVP = logical ref + app-level integrity check.

DDL source of truth: MASTER-SCHEMA.md §1.3 (R10-G01) / r1-data-integrity.md:309.

Run with:  python scripts/create_trial_indication_table.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import text  # noqa: E402

from app.database import engine  # noqa: E402

_STATEMENTS = [
    """
    CREATE TABLE IF NOT EXISTS trial_indications (
        id         UUID        PRIMARY KEY DEFAULT gen_random_uuid(),
        nct_id     VARCHAR(32) NOT NULL,                         -- logical ref -> landscape_trials.nct_id (no FK)
        indication VARCHAR(32) NOT NULL,                         -- logical ref -> therapy_areas.key (no FK until G4)
        source     VARCHAR(24) NOT NULL DEFAULT 'ctgov_query',   -- ctgov_query | ontology | manual
        created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
        CONSTRAINT uq_trial_indication UNIQUE (nct_id, indication)
    )
    """,
    "CREATE INDEX IF NOT EXISTS ix_trial_indications_indication ON trial_indications (indication)",
    "CREATE INDEX IF NOT EXISTS ix_trial_indications_nct        ON trial_indications (nct_id)",
]


def apply() -> None:
    with engine.begin() as conn:
        for stmt in _STATEMENTS:
            conn.execute(text(stmt))
    print("create_trial_indication_table: ensured trial_indications exists (+2 indexes).")


if __name__ == "__main__":
    apply()

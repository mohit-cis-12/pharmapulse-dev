"""Phase 0 (scaling plan) — create ``indication_sync_health`` (R8-S1; G12/B5).

Per-indication per-cycle completion + change-coverage health. The **full base
column set** is created here so that ``add_change_coverage_columns.py`` is a pure
ALTER adding only its 4 delta columns onto an already-existing table.
``finalize_watcher`` counts rows of this table per ``cycle_id``; the P4 health
screen surfaces ``status``/``error`` so a broken indication is visible, never
silent (isolation principle).

FK parents: ``sync_cycles.id`` (created immediately before this) and
``therapy_areas.key`` (seeded P0-A1). One of the five no-DDL tables (R8-S1).

DDL source of truth: MASTER-SCHEMA.md §1.2 (R8-S1).

Run with:  python scripts/create_indication_sync_health_table.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import text  # noqa: E402

from app.database import engine  # noqa: E402

_STATEMENTS = [
    """
    CREATE TABLE IF NOT EXISTS indication_sync_health (
        cycle_id         UUID        NOT NULL REFERENCES sync_cycles(id) ON DELETE CASCADE,
        key              VARCHAR(32) NOT NULL REFERENCES therapy_areas(key) ON DELETE CASCADE,
        status           VARCHAR(16) NOT NULL DEFAULT 'ok',     -- ok | partial | failed
        tracked_fraction FLOAT       NULL,                      -- N2.01 staged-coverage signal
        finished_at      TIMESTAMPTZ NULL,
        error            TEXT        NULL,
        -- the 4 delta columns (change_coverage_basis, tracked_trial_count,
        -- delta_scanned_count, last_full_scan_at) are ALTERed in by
        -- add_change_coverage_columns.py — NOT created here.
        PRIMARY KEY (cycle_id, key)
    )
    """,
    "CREATE INDEX IF NOT EXISTS ix_ish_cycle ON indication_sync_health (cycle_id)",
    "CREATE INDEX IF NOT EXISTS ix_ish_key   ON indication_sync_health (key)",
]


def apply() -> None:
    with engine.begin() as conn:
        for stmt in _STATEMENTS:
            conn.execute(text(stmt))
    print("create_indication_sync_health_table: ensured indication_sync_health exists (+2 indexes).")


if __name__ == "__main__":
    apply()

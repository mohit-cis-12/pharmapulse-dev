"""Phase 0 (scaling plan) — ALTER indication_sync_health: change-coverage cols (r4-ctgov).

The 4 delta columns of the Tracked-Set Coverage invariant (mechanism #5): change
detection coverage is computed over the persistent tracked set, never the
rotating fetch window. ``change_coverage_basis`` records WHICH basis was used so
'static' is distinguishable from 'not in this cycle's window'; the counts +
``last_full_scan_at`` drive the ``state_checked_at`` age SLO.
  - change_coverage_basis  tracked_set | fetch_window (declared per cycle)
  - tracked_trial_count    size of the persistent tracked set
  - delta_scanned_count    how many were actually delta-scanned this cycle
  - last_full_scan_at      last time a full (non-delta) scan completed

These 4 ONLY — the rest of the table is created by
``create_indication_sync_health_table.py``. Idempotent ADD COLUMN IF NOT EXISTS.

DDL source of truth: MASTER-SCHEMA.md §2 (add_change_coverage_columns.py) /
r4-ctgov-coverage-residual.md:58-62.

Run with:  python scripts/add_change_coverage_columns.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import text  # noqa: E402

from app.database import engine  # noqa: E402

_STATEMENTS = [
    "ALTER TABLE indication_sync_health ADD COLUMN IF NOT EXISTS change_coverage_basis VARCHAR(16)",
    "ALTER TABLE indication_sync_health ADD COLUMN IF NOT EXISTS tracked_trial_count   INTEGER",
    "ALTER TABLE indication_sync_health ADD COLUMN IF NOT EXISTS delta_scanned_count   INTEGER",
    "ALTER TABLE indication_sync_health ADD COLUMN IF NOT EXISTS last_full_scan_at     TIMESTAMPTZ",
]


def apply() -> None:
    with engine.begin() as conn:
        for stmt in _STATEMENTS:
            conn.execute(text(stmt))
    print(f"add_change_coverage_columns: applied {len(_STATEMENTS)} ALTER(s).")


if __name__ == "__main__":
    apply()

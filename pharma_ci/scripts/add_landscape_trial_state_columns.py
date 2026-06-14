"""Phase 0 (scaling plan) — ALTER landscape_trials: change-detection state (r3/r4-ctgov).

The per-trial state fingerprint the Tracked-Set Coverage invariant (mechanism #5)
reads: ``state_hash`` captures the trial's material state, ``state_changed_at``
stamps a detected change, and ``state_checked_at`` stamps the last visit — so the
SLO can surface any tracked trial not visited within its cadence (distinguishing
'static' from 'not in this window'). First-sight is baseline-not-movement (K3.12).

Idempotent ADD COLUMN IF NOT EXISTS via ``engine.begin()``.

DDL source of truth: MASTER-SCHEMA.md §2 (add_landscape_trial_state_columns.py) /
r3-ctgov-contract.md:393-394 / r4-ctgov-coverage-residual.md:67.

Run with:  python scripts/add_landscape_trial_state_columns.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import text  # noqa: E402

from app.database import engine  # noqa: E402

_STATEMENTS = [
    "ALTER TABLE landscape_trials ADD COLUMN IF NOT EXISTS state_hash       CHAR(16)",
    "ALTER TABLE landscape_trials ADD COLUMN IF NOT EXISTS state_changed_at TIMESTAMPTZ",
    "ALTER TABLE landscape_trials ADD COLUMN IF NOT EXISTS state_checked_at TIMESTAMPTZ",
]


def apply() -> None:
    with engine.begin() as conn:
        for stmt in _STATEMENTS:
            conn.execute(text(stmt))
    print(f"add_landscape_trial_state_columns: applied {len(_STATEMENTS)} ALTER(s).")


if __name__ == "__main__":
    apply()

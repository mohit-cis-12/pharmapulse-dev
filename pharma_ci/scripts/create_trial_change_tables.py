"""Phase 3 — create trial_versions and trial_changes (idempotent).

Run with:  python scripts/create_trial_change_tables.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.database import Base, engine  # noqa: E402
from app.models.trial_change import TrialChange, TrialVersion  # noqa: E402


def create() -> None:
    Base.metadata.create_all(
        bind=engine,
        tables=[TrialVersion.__table__, TrialChange.__table__],
        checkfirst=True,
    )
    print("create_trial_change_tables: trial_versions, trial_changes ready.")


if __name__ == "__main__":
    create()

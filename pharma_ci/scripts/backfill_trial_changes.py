"""Backfill trial changes from CT.gov record history for tracked trials.

For a capped sample of LandscapeTrials (most-recently-synced first), fetch the
CT.gov version history and persist graded trial_changes + trial_versions. Makes
network calls — run manually / via the Celery task, NOT in the init chain.

Usage:  python scripts/backfill_trial_changes.py [LIMIT]
"""
from __future__ import annotations

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import select  # noqa: E402

from app.database import SessionLocal  # noqa: E402
from app.models.intelligence import LandscapeTrial  # noqa: E402
from app.trial_history import record_changes_for_trial  # noqa: E402


def run(limit: int = 60) -> None:
    with SessionLocal() as db:
        trials = db.execute(
            select(LandscapeTrial)
            .order_by(LandscapeTrial.last_synced_at.desc().nullslast())
            .limit(limit)
        ).scalars().all()
        total_changes = 0
        ok = 0
        for i, t in enumerate(trials, 1):
            try:
                n = record_changes_for_trial(
                    db, t.nct_id, indication=t.indication, asset=t.asset,
                    sponsor=t.sponsor_raw, title=t.title, deep=True,
                )
                total_changes += n
                ok += 1
                if n:
                    print(f"  [{i}/{len(trials)}] {t.nct_id}: +{n} changes")
            except Exception as exc:  # noqa: BLE001
                print(f"  [{i}/{len(trials)}] {t.nct_id}: skip ({exc})")
            time.sleep(0.4)  # be polite to CT.gov
    print(f"backfill_trial_changes: {ok}/{len(trials)} trials ok, {total_changes} new changes.")


if __name__ == "__main__":
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 60
    run(n)

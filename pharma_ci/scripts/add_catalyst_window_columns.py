"""Add window_start / window_end / status / prev_event_date to catalysts.

Slice 1.3 — catalyst readout-window model (D05 P033 S010/S011): every catalyst
carries an honest (window_start, window_end) band derived from its
date_precision, plus a lifecycle status (scheduled | occurred | cancelled |
slipped) and the previous date when a readout slips.

ALTER-in-place with IF NOT EXISTS guards (idempotent, same approach as
add_article_columns.py), then backfill windows for rows that pre-date the
columns. On a fresh database create_all() already made the columns and there
are no rows, so this is a safe no-op.

Run with:  python scripts/add_catalyst_window_columns.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import select, text  # noqa: E402

from app.catalyst_windows import derive_window  # noqa: E402
from app.database import SessionLocal, engine  # noqa: E402
from app.models.intelligence import Catalyst  # noqa: E402

# Tuple of (column DDL, index DDL-or-None). IF NOT EXISTS keeps re-runs idempotent.
_STATEMENTS = [
    (
        "ALTER TABLE catalysts ADD COLUMN IF NOT EXISTS window_start DATE",
        None,
    ),
    (
        "ALTER TABLE catalysts ADD COLUMN IF NOT EXISTS window_end DATE",
        None,
    ),
    (
        "ALTER TABLE catalysts ADD COLUMN IF NOT EXISTS status VARCHAR(16) "
        "NOT NULL DEFAULT 'scheduled'",
        "CREATE INDEX IF NOT EXISTS ix_catalysts_status ON catalysts (status)",
    ),
    (
        "ALTER TABLE catalysts ADD COLUMN IF NOT EXISTS prev_event_date DATE",
        None,
    ),
]


def apply() -> None:
    with engine.begin() as conn:
        for alter, index in _STATEMENTS:
            conn.execute(text(alter))
            if index:
                conn.execute(text(index))

    # Backfill windows for pre-existing catalysts (event_date + date_precision
    # → band), same derivation the sync/extraction paths now apply on upsert.
    backfilled = 0
    with SessionLocal() as db:
        rows = db.execute(
            select(Catalyst).where(Catalyst.window_start.is_(None))
        ).scalars().all()
        for c in rows:
            c.window_start, c.window_end = derive_window(c.event_date, c.date_precision)
            backfilled += 1
        db.commit()

    print(
        f"add_catalyst_window_columns: applied {len(_STATEMENTS)} ALTERs, "
        f"backfilled windows for {backfilled} catalysts."
    )


if __name__ == "__main__":
    apply()

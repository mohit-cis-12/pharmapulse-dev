"""Add the ``impact`` JSONB column to catalysts.

Slice 3.3 — catalyst impact estimation (D05 P037 S001): each upcoming catalyst
carries a stored impact assessment ``{magnitude, severity_tier,
affected_assets, so_what, computed_at}`` computed by ``app.catalyst_impact``
(transparent rule-based magnitude + ``competes_with`` graph read-through).

ALTER-in-place with an IF NOT EXISTS guard (idempotent, same approach as
add_catalyst_window_columns.py). On a fresh database create_all() already made
the column, so this is a safe no-op. No backfill here: the landscape sync tail
and POST /catalysts/recompute-impact populate values.

Run with:  python scripts/add_catalyst_impact_column.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import text  # noqa: E402

from app.database import engine  # noqa: E402

# IF NOT EXISTS keeps re-runs idempotent.
_STATEMENTS = [
    "ALTER TABLE catalysts ADD COLUMN IF NOT EXISTS impact JSONB",
]


def apply() -> None:
    with engine.begin() as conn:
        for stmt in _STATEMENTS:
            conn.execute(text(stmt))
    print(
        f"add_catalyst_impact_column: applied {len(_STATEMENTS)} ALTER(s) "
        "(catalysts.impact JSONB, null until the impact pass scores it)."
    )


if __name__ == "__main__":
    apply()

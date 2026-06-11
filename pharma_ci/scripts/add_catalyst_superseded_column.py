"""Add the ``superseded_by`` UUID column to catalysts.

Slice 4.2 — authoritative regulatory catalysts (D11 P076 S006 / D05 P035 S001):
when a confirmed FDA AdComm/PDUFA date lands, same-subject catalysts from
lower-rank sources (ct_gov, corpus_llm) within ±120 days are marked superseded
by pointing this column at the authoritative row's id — kept for provenance,
hidden from the list API by default (``app.catalyst_precedence``).

ALTER-in-place with an IF NOT EXISTS guard (idempotent, same approach as
add_catalyst_impact_column.py). On a fresh database create_all() already made
the column, so this is a safe no-op. No backfill: the column starts null and
only the precedence pass sets it.

Run with:  python scripts/add_catalyst_superseded_column.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import text  # noqa: E402

from app.database import engine  # noqa: E402

# IF NOT EXISTS keeps re-runs idempotent.
_STATEMENTS = [
    "ALTER TABLE catalysts ADD COLUMN IF NOT EXISTS superseded_by UUID",
    "CREATE INDEX IF NOT EXISTS ix_catalysts_superseded_by "
    "ON catalysts (superseded_by)",
]


def apply() -> None:
    with engine.begin() as conn:
        for stmt in _STATEMENTS:
            conn.execute(text(stmt))
    print(
        f"add_catalyst_superseded_column: applied {len(_STATEMENTS)} statement(s) "
        "(catalysts.superseded_by UUID, null until an authoritative row outranks it)."
    )


if __name__ == "__main__":
    apply()

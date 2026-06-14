"""Phase 0 (scaling plan) — ALTER kg_edges: confidence/review/indications (r2-routing, r3-rbac).

Adds the edge-quality + tenant-membership columns to the knowledge-graph edges:
  - confidence     edge confidence score
  - review_status  machine_confident | confirmed | rejected (M3.07 pattern review)
  - provenance     how the edge was derived
  - indications    VARCHAR(32)[] — the indications this edge belongs to (an
                   entitlement-bearing membership plane, mechanism #4 hash-chained);
                   GIN-indexed for ``&&`` scope reads

Idempotent ADD COLUMN IF NOT EXISTS via ``engine.begin()``.

DDL source of truth: MASTER-SCHEMA.md §2 (add_kg_edge_columns.py) /
r2-routing-quality.md:559-561 / r3-rbac-graph-dr.md:41-42.

Run with:  python scripts/add_kg_edge_columns.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import text  # noqa: E402

from app.database import engine  # noqa: E402

_STATEMENTS = [
    "ALTER TABLE kg_edges ADD COLUMN IF NOT EXISTS confidence    FLOAT",
    "ALTER TABLE kg_edges ADD COLUMN IF NOT EXISTS review_status VARCHAR(16)",
    "ALTER TABLE kg_edges ADD COLUMN IF NOT EXISTS provenance    VARCHAR(48)",
    "ALTER TABLE kg_edges ADD COLUMN IF NOT EXISTS indications   VARCHAR(32)[] NOT NULL DEFAULT '{}'",
    "CREATE INDEX IF NOT EXISTS ix_kg_edges_indications ON kg_edges USING GIN (indications)",
]


def apply() -> None:
    with engine.begin() as conn:
        for stmt in _STATEMENTS:
            conn.execute(text(stmt))
    print(f"add_kg_edge_columns: applied {len(_STATEMENTS)} statement(s).")


if __name__ == "__main__":
    apply()

"""Phase 0 (scaling plan) — create ``indication_ownership`` (N2.03 cost attribution).

Maps each indication to the owning tenant so per-indication external/LLM spend
rolls up to a per-tenant total (the composition-discipline per-tenant cap,
mechanism #3). ``tenant_id``/``indication`` are logical refs (the unique
constraint, not a hard FK, guards the pairing) so a re-key never needs a cascade.

DDL source of truth: MASTER-SCHEMA.md §1.3 / r2-ctgov-enrich-blast.md:417.

Run with:  python scripts/create_attribution_tables.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import text  # noqa: E402

from app.database import engine  # noqa: E402

_STATEMENTS = [
    """
    CREATE TABLE IF NOT EXISTS indication_ownership (
        id         UUID PRIMARY KEY DEFAULT gen_random_uuid(),
        tenant_id  UUID        NOT NULL,                  -- logical ref -> tenants.id
        indication VARCHAR(32) NOT NULL,                  -- logical ref -> therapy_areas.key
        created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
        CONSTRAINT uq_tenant_ind UNIQUE (tenant_id, indication)
    )
    """,
    "CREATE INDEX IF NOT EXISTS ix_ownership_ind ON indication_ownership (indication)",
]


def apply() -> None:
    with engine.begin() as conn:
        for stmt in _STATEMENTS:
            conn.execute(text(stmt))
    print("create_attribution_tables: ensured indication_ownership exists (+1 index).")


if __name__ == "__main__":
    apply()

"""Phase 0 (scaling plan) — create ``contract_probes`` (GM-1; mechanism #4).

The live-contract registry: one row per external API contract (CT.gov, embedding
provider, ...) with the freshness invariant (``max_fixture_age_days``) and the
live-canary timestamps. The build fails when the CI fixture is staler than the
API's last observed change — so a contract test can never be green on a stale
fixture (the "verification anchored to the wrong artifact" class, mechanism #4).

DDL source of truth: MASTER-SCHEMA.md §1.3 / r4-contract-integrity.md:63.

Run with:  python scripts/create_contract_probes_table.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import text  # noqa: E402

from app.database import engine  # noqa: E402

_STATEMENTS = [
    """
    CREATE TABLE IF NOT EXISTS contract_probes (
        name                    VARCHAR(64) PRIMARY KEY,          -- 'ctgov_public_v2' | 'embedding' | ...
        provider                VARCHAR(32) NOT NULL,
        gates_deploy            BOOLEAN NOT NULL DEFAULT true,
        last_live_ok_at         TIMESTAMPTZ,
        last_observed_change_at TIMESTAMPTZ,
        fixture_captured_at     TIMESTAMPTZ,
        max_fixture_age_days    INTEGER NOT NULL DEFAULT 14,
        enabled                 BOOLEAN NOT NULL DEFAULT true
    )
    """,
]


def apply() -> None:
    with engine.begin() as conn:
        for stmt in _STATEMENTS:
            conn.execute(text(stmt))
    print("create_contract_probes_table: ensured contract_probes exists.")


if __name__ == "__main__":
    apply()

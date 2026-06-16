"""Phase 0 (scaling plan) — tenant substrate (P0-C2 / r8-buildorder D1).

Materializes the multi-tenancy substrate that mechanisms #1 (Tenant-Scope
Enforcement Gateway) and #4 (entitlement-data integrity) rest on, and that the
G17 onboarding saga INSERTs into:
  - ``users.tenant_id``         NULL = platform-internal principal (sees all)
  - ``tenants``                 one row per customer org, with per-tenant budgets/caps
  - ``tenant_indication_grant`` the entitlement: which indications a tenant may see

``tenant_indication_grant.indication`` FKs ``therapy_areas.key`` (seeded by
P0-A1), so this MUST run after ``seed_therapy_areas.py``. No ``ON UPDATE
CASCADE`` — ``key`` is immutable (rename is an alias insert).

DDL source of truth: MASTER-SCHEMA.md §1.3 (Tenant substrate) /
r1-sequencing-rbac.md:54-67.

Run with:  python scripts/create_tenant_tables.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import text  # noqa: E402

from app.database import engine  # noqa: E402

_STATEMENTS = [
    # NULL = platform-internal (sees all). Logical column; the resolver reads it.
    "ALTER TABLE users ADD COLUMN IF NOT EXISTS tenant_id UUID NULL",
    """
    CREATE TABLE IF NOT EXISTS tenants (
        id                   UUID PRIMARY KEY DEFAULT gen_random_uuid(),
        name                 VARCHAR(255)  NOT NULL,
        monthly_budget_usd   NUMERIC(12,2) NULL,          -- NULL = unlimited (N2.03)
        ctgov_daily_req_cap  INTEGER       NULL,
        google_daily_req_cap INTEGER       NULL,
        created_at           TIMESTAMPTZ   NOT NULL DEFAULT now()
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS tenant_indication_grant (
        tenant_id  UUID        NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
        indication VARCHAR(32) NOT NULL REFERENCES therapy_areas(key) ON DELETE CASCADE,
        PRIMARY KEY (tenant_id, indication)
    )
    """,
]


def apply() -> None:
    with engine.begin() as conn:
        for stmt in _STATEMENTS:
            conn.execute(text(stmt))
    print(f"create_tenant_tables: applied {len(_STATEMENTS)} statement(s) "
          "(users.tenant_id, tenants, tenant_indication_grant).")


if __name__ == "__main__":
    apply()

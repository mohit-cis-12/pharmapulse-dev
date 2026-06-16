"""Phase 0 (scaling plan) — create the ``ctgov_contract_status`` VIEW (§1.4).

Resolves the table-vs-view ownership collision (R8-S5): N2.07 originally created
``ctgov_contract_status`` as a TABLE, but r4-contract-integrity redefines it as a
VIEW over the generalized ``contract_probe_status``. There is exactly ONE physical
table (``contract_probe_status``); ``ctgov_contract_status`` is a
``WHERE probe_name LIKE 'ctgov_%'`` view over it (one mechanism per object). The
N2.07 ``create_ctgov_contract_status_table.py`` script is intentionally NOT in the
manifest. Runs AFTER ``contract_probe_status`` exists.

``CREATE OR REPLACE VIEW`` is the idempotency primitive here.

DDL source of truth: MASTER-SCHEMA.md §1.4 / r4-contract-integrity.md §A.2.1/A.5.

Run with:  python scripts/create_ctgov_contract_status_view.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import text  # noqa: E402

from app.database import engine  # noqa: E402

_STATEMENTS = [
    """
    CREATE OR REPLACE VIEW ctgov_contract_status AS
        SELECT id, probe_name AS surface, checked_at, ok, detail,
               'v2'::varchar(8) AS api_version
        FROM contract_probe_status
        WHERE probe_name LIKE 'ctgov_%'
    """,
]


def apply() -> None:
    with engine.begin() as conn:
        for stmt in _STATEMENTS:
            conn.execute(text(stmt))
    print("create_ctgov_contract_status_view: ensured ctgov_contract_status VIEW (over contract_probe_status).")


if __name__ == "__main__":
    apply()

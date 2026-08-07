"""Phase 0 (scaling plan) — create ``llm_usage`` (P0-D1, the R10-G04 merged shape).

The cost ledger — a row per LLM call forever. It is the hard cost-guardrail's
measurement surface: it proves global-once passes run once per cycle regardless
of indication count.

**R10-G04 merge:** part-0 and r2-ctgov-enrich-blast defined ``llm_usage`` with
mutually-exclusive shapes. This is the single reconciled shape — part-0's
composite ``(id, created_at)`` UUID PK (hypertable-ready, so P4-F3's
``create_hypertable`` + retention needs no PK rewrite) PLUS r2's
``tenant_id``/``article_id`` attribution columns and the
``ix_llm_usage_tenant_ind`` index the N2.03 ``GROUP BY tenant_id`` cost rollup
reads. ``tenant_id``/``article_id`` are logical refs (NULL = global-once,
correctly unattributable). On any conflict THIS shape governs.

DDL source of truth: MASTER-SCHEMA.md §1.3 (the R10-G04 merge).

Run with:  python scripts/create_llm_usage_table.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import text  # noqa: E402

from app.database import engine  # noqa: E402

_STATEMENTS = [
    """
    CREATE TABLE IF NOT EXISTS llm_usage (
        id                UUID         NOT NULL DEFAULT gen_random_uuid(),
        workload          VARCHAR(48)  NOT NULL,        -- relevance_gate | enrich | catalyst | brief | alert_gen | ...
        model             VARCHAR(100) NULL,
        prompt_tokens     INTEGER      NOT NULL DEFAULT 0,
        completion_tokens INTEGER      NOT NULL DEFAULT 0,
        cache_hit_tokens  INTEGER      NULL,            -- cached/uncached split of prompt_tokens;
        cache_miss_tokens INTEGER      NULL,            -- NULL = predates recording (not "zero cached")
        est_cost_usd      NUMERIC(12,6) NOT NULL DEFAULT 0,
        tenant_id         UUID         NULL,            -- [R10-G04] logical -> tenants.id; NULL = global-once
        indication        VARCHAR(32)  NULL,            -- NULL for global-once passes (correct: not per-indication)
        article_id        UUID         NULL,            -- [R10-G04] logical -> articles.id (hypertable, no FK — G22)
        created_at        TIMESTAMPTZ  NOT NULL DEFAULT now(),
        PRIMARY KEY (id, created_at)                    -- composite so it can become a hypertable (G24)
    )
    """,
    "CREATE INDEX IF NOT EXISTS ix_llm_usage_created    ON llm_usage (created_at)",
    "CREATE INDEX IF NOT EXISTS ix_llm_usage_workload   ON llm_usage (workload, created_at)",
    "CREATE INDEX IF NOT EXISTS ix_llm_usage_tenant_ind ON llm_usage (tenant_id, indication)",
]


def apply() -> None:
    with engine.begin() as conn:
        for stmt in _STATEMENTS:
            conn.execute(text(stmt))
    print("create_llm_usage_table: ensured llm_usage exists (+3 indexes).")


if __name__ == "__main__":
    apply()

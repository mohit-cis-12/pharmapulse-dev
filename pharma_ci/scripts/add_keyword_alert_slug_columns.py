"""Phase 0 (scaling plan) — ALTER keyword_rules + alert_topics: slug column (G21).

Adds a nullable, immutable ``slug`` to the two per-feed config tables. G21
requires slugs be explicitly SEEDED (not derived at migration) so a rule's slug
is a stable reference; that **slug-pinning is P3 work** (when
``seed_keyword_rules.py``/``seed_alert_topics.py`` are taught to write slugs).
Phase 0 adds only the nullable COLUMN — order-independent and harmless on the
existing rows — and reserves the DAG position; the pinning ordering invariant
(slug ALTER before the slug-writing seed) is honored when P3 lands.

Idempotent ADD COLUMN IF NOT EXISTS via ``engine.begin()``.

DDL source of truth: MASTER-SCHEMA.md §2 (add_keyword_alert_slug_columns.py) /
part-0-phase-0.md "Slug columns" (lands in P3) / r1-data-integrity.md:956-957.

Run with:  python scripts/add_keyword_alert_slug_columns.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import text  # noqa: E402

from app.database import engine  # noqa: E402

_STATEMENTS = [
    "ALTER TABLE keyword_rules ADD COLUMN IF NOT EXISTS slug VARCHAR(64)",
    "ALTER TABLE alert_topics  ADD COLUMN IF NOT EXISTS slug VARCHAR(64)",
]


def apply() -> None:
    with engine.begin() as conn:
        for stmt in _STATEMENTS:
            conn.execute(text(stmt))
    print(f"add_keyword_alert_slug_columns: applied {len(_STATEMENTS)} ALTER(s).")


if __name__ == "__main__":
    apply()

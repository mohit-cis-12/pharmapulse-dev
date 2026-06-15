"""Phase 0 (scaling plan) — covering indexes + the K3.08 keystone (P0-F2, §3.2).

Runs LAST in the Phase-0 block, after every table + column exists (an index must
never precede its table). Covers the hot lookups AND builds the mechanism-#3
keystone partial-unique index.

**The K3.08 keystone (mechanism #3 fork-prevention):**
``uq_therapy_area_active_ontology_term`` enforces "at most one ACTIVE therapy area
per ontology term" — keyed on ``status = 'active'`` (the lifecycle axis added by
``add_therapy_area_lifecycle_columns.py``), NOT ``onboarding_status``. Conflating
the two would let a draft/paused row defeat the fork guard, so the lifecycle
``status`` column is the load-bearing prerequisite for this index.

All ``CREATE INDEX IF NOT EXISTS`` — idempotent.

DDL source of truth: MASTER-SCHEMA.md §3.2 (keystone) / part-0-phase-0.md §P0-F2.

Run with:  python scripts/add_phase0_indexes.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import text  # noqa: E402

from app.database import engine  # noqa: E402

_STATEMENTS = [
    # ── covering indexes for the hot lookups (P0-F2) ──
    "CREATE INDEX IF NOT EXISTS ix_source_feeds_feed_key ON source_feeds (feed_key)",
    "CREATE INDEX IF NOT EXISTS ix_article_feeds_feed_key2 ON article_feeds (feed_key)",
    "CREATE INDEX IF NOT EXISTS ix_uia_user2 ON user_indication_assignment (user_id)",
    "CREATE INDEX IF NOT EXISTS ix_uia_ind2  ON user_indication_assignment (indication)",
    # the dispatcher due-selection predicate (G29): pick due indications by tier + staleness
    "CREATE INDEX IF NOT EXISTS ix_therapy_areas_tier_synced ON therapy_areas (activity_tier, last_synced_at)",
    # P2 B2 read-switch: feed membership lookups (WHERE feed_key=:k -> article_id; GROUP BY
    # feed_key counting distinct article_id) become index-only at 3,000-feed scale.
    "CREATE INDEX IF NOT EXISTS ix_article_feeds_feedkey_article ON article_feeds (feed_key, article_id)",
    # ── the K3.08 keystone partial-unique index (mechanism #3) ──
    "CREATE UNIQUE INDEX IF NOT EXISTS uq_therapy_area_active_ontology_term "
    "ON therapy_areas (ontology_term_id) "
    "WHERE status = 'active' AND ontology_term_id IS NOT NULL",
]


def apply() -> None:
    with engine.begin() as conn:
        for stmt in _STATEMENTS:
            conn.execute(text(stmt))
    print(f"add_phase0_indexes: applied {len(_STATEMENTS)} index statement(s) (incl. K3.08 keystone).")


if __name__ == "__main__":
    apply()

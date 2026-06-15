"""P3-B1 (scaling plan) — create ``feed_config_overrides`` (the per-feed override STORE).

Config-as-Template = ``effective = template ⊕ overrides``. The class defaults live in
``config_templates`` (P0-A0); THIS table holds the sparse, per-feed DELTAS a feed applies on
top of its inherited class template. One row per feed (``feed_key`` = ``therapy_areas.key``); the
``payload`` JSONB is shaped EXACTLY like ``ConfigTemplate.payload`` — ``{kind: delta}`` over the
templatable kinds (keyword_rules / views / alert_criteria / competition_groups / alert_filter /
filter_config) — so ``app.config_resolver.resolve`` folds it through the same A4 merge primitives
it uses for inheritance. A feed with no customizations has NO row here (onboarding #3,001 adds
zero override rows — it just inherits its class).

This is the store the resolver's ``overrides`` param was reserved for (P3-A2). Until now the
resolver could only return the pure class-template effective config; with this table present it
auto-loads a feed's deltas on every read.

Idempotent raw DDL (``CREATE TABLE IF NOT EXISTS``) via ``engine.begin()`` — safe to re-run on
every ``docker compose up``. ``feed_key`` FKs ``therapy_areas(key)`` (the unique registry key)
ON DELETE CASCADE so a retired feed's overrides vanish with it.

DDL source of truth: MASTER-SCHEMA.md §1.3 / part-3.md §B1.

Run with:  python scripts/create_feed_config_overrides_table.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import text  # noqa: E402

from app.database import engine  # noqa: E402

_STATEMENTS = [
    """
    CREATE TABLE IF NOT EXISTS feed_config_overrides (
        feed_key    VARCHAR(32)  PRIMARY KEY
                    REFERENCES therapy_areas(key) ON DELETE CASCADE,
        payload     JSONB        NOT NULL DEFAULT '{}'::jsonb,  -- {kind: delta} deltas over the class
        version     INTEGER      NOT NULL DEFAULT 1,            -- bumped on every override write
        created_at  TIMESTAMPTZ  NOT NULL DEFAULT now(),
        updated_at  TIMESTAMPTZ  NULL
    )
    """,
]


def apply() -> None:
    with engine.begin() as conn:
        for stmt in _STATEMENTS:
            conn.execute(text(stmt))
    print("create_feed_config_overrides_table: ensured feed_config_overrides exists.")


if __name__ == "__main__":
    apply()

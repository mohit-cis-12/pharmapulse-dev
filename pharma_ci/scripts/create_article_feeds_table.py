"""Phase 0 (scaling plan) — create ``article_feeds`` (P0-B2, with the G22 fix).

One article -> many feeds: the membership plane that makes "one crawl, many
indications" work (a single URL matching two indications reaches BOTH feeds
without re-ingesting). Under mechanism #2 this is the **authoritative**
membership plane; ``content_indications[]`` is a derived cache.

**G22:** ``articles`` is a TimescaleDB hypertable whose PK is the composite
``(id, scraped_at)``, so a simple FK on ``article_id`` alone cannot target it.
``article_id`` is therefore a **logical reference (no enforced FK)** — the same
convention the codebase already uses for ``Catalyst.article_id`` /
``Signal.article_id``. App-level integrity is enforced by the P2 reconciler.
``feed_key`` keeps a real FK (its parent is a normal table). The
``matched_by='dedup_union'`` slot reserves the additive-dedup semantics (G26:
dedup unions links onto the primary, never drops them).

DDL source of truth: part-0-phase-0.md §P0-B2 / MASTER-SCHEMA.md §1.1.

Run with:  python scripts/create_article_feeds_table.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import text  # noqa: E402

from app.database import engine  # noqa: E402

_STATEMENTS = [
    """
    CREATE TABLE IF NOT EXISTS article_feeds (
        id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
        article_id  UUID        NOT NULL,                   -- logical ref to articles.id (NO FK: composite-PK hypertable)
        feed_key    VARCHAR(32) NOT NULL REFERENCES therapy_areas(key) ON DELETE CASCADE,
        matched_by  VARCHAR(32) NULL,                       -- 'keyword_rule' | 'freshrss' | 'backfill' | 'dedup_union'
        created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
        UNIQUE (article_id, feed_key)
    )
    """,
    "CREATE INDEX IF NOT EXISTS ix_article_feeds_feed_key ON article_feeds (feed_key)",
    "CREATE INDEX IF NOT EXISTS ix_article_feeds_article  ON article_feeds (article_id)",
]


def apply() -> None:
    with engine.begin() as conn:
        for stmt in _STATEMENTS:
            conn.execute(text(stmt))
    print("create_article_feeds_table: ensured article_feeds exists (+2 indexes).")


if __name__ == "__main__":
    apply()

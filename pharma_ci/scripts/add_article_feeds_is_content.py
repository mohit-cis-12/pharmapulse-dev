"""P2 expansion B4-pre2 — ALTER article_feeds: is_content (content-vs-surfacing discriminator).

The membership expansion (INGEST_NM_EXPAND) makes one article a member of BOTH its content
feeds (what it is ABOUT) and its surfacing feeds (which keyword rule matched at crawl). The
authoritative plane unions them; ``content_indications[]`` derives the FULL union (decision B).
But several "about-ness" readers (the S012 landscape asset-buzz gate, the entity/analytics
by-indication tallies, the brief primary-indication pick) need STRICT content membership, NOT the
surfacing-inflated union. ``routing_basis`` alone cannot recover it: ``attach`` (keyword_rule, at
crawl) precedes ``PROMOTE`` (content_scan, at enrich) under ``ON CONFLICT DO NOTHING``, so a feed
that is BOTH surfacing and content keeps ``keyword_rule`` — a content_scan-subset reader would then
UNDER-count those (the bulk of on-topic articles).

``is_content`` is the fix: a per-row boolean that ``PROMOTE`` maintains = "the content scan
classifies this feed as about-ness". Full membership stays ``feed_keys_for`` (all rows); about-ness
becomes ``feed_keys_for WHERE is_content``. DEFAULT false (a surfacing/unknown row is not content
until PROMOTE marks it); the backfill below seeds every EXISTING row true because pre-expansion the
whole plane is content_scan == content membership (gate-proven). Idempotent: the ALTER is
``IF NOT EXISTS`` and the backfill only ever flips content_scan rows false->true, never true->false,
so re-running (incl. post-flip with keyword_rule rows present) is a no-op.

DDL source of truth: MASTER-SCHEMA.md §2 (this script) / r4-fleet-coordinator.md §2c (about-ness
is the content-scan classification, distinct from the surfacing-unioned membership cache).

Run with:  python scripts/add_article_feeds_is_content.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import text  # noqa: E402

from app.database import engine  # noqa: E402

_STATEMENTS = [
    "ALTER TABLE article_feeds ADD COLUMN IF NOT EXISTS is_content BOOLEAN NOT NULL DEFAULT false",
    # Seed existing rows: pre-expansion the plane is 100% content_scan == content membership, so
    # every content_scan (or legacy NULL-basis) row IS a content feed. Idempotent + monotonic
    # (only false->true for content_scan rows; never touches keyword_rule/source_crawl surfacing rows).
    "UPDATE article_feeds SET is_content = true "
    "WHERE NOT is_content AND (routing_basis = 'content_scan' OR routing_basis IS NULL)",
    # Partial index for the about-ness reads (feeds an article is a CONTENT member of).
    "CREATE INDEX IF NOT EXISTS ix_article_feeds_is_content ON article_feeds (feed_key, article_id) "
    "WHERE is_content",
]


def apply() -> None:
    with engine.begin() as conn:
        for stmt in _STATEMENTS:
            conn.execute(text(stmt))
    print(f"add_article_feeds_is_content: applied {len(_STATEMENTS)} statement(s).")


if __name__ == "__main__":
    apply()

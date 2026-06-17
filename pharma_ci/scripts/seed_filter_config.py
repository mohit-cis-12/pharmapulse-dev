"""Seed the ``feed_filter_configs`` table — one row per feed.

Creates a default filter config for MASH / AUD / ALD: the publisher blocklist
pre-filled from ``app.filtering.DEFAULT_BLOCKED_PUBLISHERS`` (so the user sees
and can edit the existing defaults), a 24h recency window, AI relevance gate
on, and empty include / exclude keyword lists.

Idempotent: ``INSERT ... ON CONFLICT (feed_key) DO NOTHING``.

Run with:  python scripts/seed_filter_config.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy.dialects.postgresql import insert as pg_insert  # noqa: E402

from app.database import SessionLocal  # noqa: E402
from app.filtering import DEFAULT_BLOCKED_PUBLISHERS, DEFAULT_RECENCY_HOURS  # noqa: E402
from app.indications import get_enabled_keys  # noqa: E402
from app.models.feed_filter import FeedFilterConfig  # noqa: E402

# Offline fallback only — the live feed list comes from the registry so a newly
# onboarded indication (e.g. BC_HRP) gets a default filter config with no code change.
FALLBACK_FEEDS = ["MASH", "AUD", "ALD"]


def seed() -> None:
    """Insert a default filter config per registered feed, skipping feeds that exist."""
    with SessionLocal() as db:
        feeds = get_enabled_keys(db) or FALLBACK_FEEDS
        rows = [
            {
                "feed_key": feed,
                "include_keywords": [],
                "exclude_keywords": [],
                "blocked_publishers": list(DEFAULT_BLOCKED_PUBLISHERS),
                "recency_hours": DEFAULT_RECENCY_HOURS,
                "ai_relevance_enabled": True,
            }
            for feed in feeds
        ]
        stmt = pg_insert(FeedFilterConfig).values(rows)
        stmt = stmt.on_conflict_do_nothing(index_elements=["feed_key"])
        result = db.execute(stmt)
        db.commit()
        inserted = result.rowcount if result.rowcount is not None else 0
    print(
        f"seed_filter_config: {len(rows)} feeds prepared, "
        f"{inserted} inserted (rest skipped)."
    )


if __name__ == "__main__":
    seed()

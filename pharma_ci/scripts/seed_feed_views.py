"""Seed the three system feed views per feed.

  * Leadership brief  — only material, dated, on-topic developments.
  * On-topic monitoring (DEFAULT) — everything about our universe, any
    materiality, with off-topic / exclusion-criteria-only mentions hidden.
  * Everything — the unfiltered firehose (incl. off-topic mentions). The
    "never blindsided" safety net: nothing is ever silently inaccessible.

Idempotent: the system presets are rebuilt on every run (delete is_system rows,
re-insert), so editing a preset here and re-running updates it. User-created
views (is_system = False) are never touched.

Run with:  python scripts/seed_feed_views.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.database import SessionLocal  # noqa: E402
from app.indications import get_enabled_keys  # noqa: E402
from app.models.feed_view import FeedView  # noqa: E402

# Offline fallback only — the live feed list comes from the registry so every
# registered indication (e.g. BC_HRP) gets the system preset views, no code change.
FALLBACK_FEEDS = ["MASH", "AUD", "ALD"]

PRESETS = [
    {
        "name": "Leadership brief",
        "is_default": False,
        "position": 0,
        # Calibrated against real data: min_materiality 60 + hide_undated emptied
        # the lens — the genuinely material on-topic items (e.g. Madrigal Rezdiffra
        # data, materiality 91) carry no parsed publish date, while the dated
        # high/medium items are off-topic trials (dropped by exclude_mention_only).
        # Lower the bar to 45 and don't require a parsed date so the flagship lens
        # surfaces material, on-topic developments instead of nothing.
        "criteria": {
            "content_types": [], "event_types": [], "source_tiers": [],
            "priority": ["high", "medium"], "min_materiality": 45,
            "recency_hours": None, "hide_undated": False,
            "exclude_mention_only": True,
        },
    },
    {
        "name": "On-topic monitoring",
        "is_default": True,
        "position": 1,
        "criteria": {
            "content_types": [], "event_types": [], "source_tiers": [],
            "priority": [], "min_materiality": 0, "recency_hours": None,
            "hide_undated": False, "exclude_mention_only": True,
        },
    },
    {
        "name": "Everything",
        "is_default": False,
        "position": 2,
        "criteria": {},  # no filtering — the full firehose
    },
]


def seed() -> None:
    inserted = 0
    with SessionLocal() as db:
        feeds = get_enabled_keys(db) or FALLBACK_FEEDS
        # Rebuild system presets only; leave user views intact.
        for v in (
            db.query(FeedView)
            .filter(FeedView.is_system.is_(True), FeedView.feed_key.in_(feeds))
            .all()
        ):
            db.delete(v)
        db.flush()
        for feed in feeds:
            for preset in PRESETS:
                db.add(
                    FeedView(
                        feed_key=feed,
                        name=preset["name"],
                        is_default=preset["is_default"],
                        is_system=True,
                        position=preset["position"],
                        criteria=preset["criteria"],
                    )
                )
                inserted += 1
        db.commit()
    print(f"seed_feed_views: {inserted} system preset views (re)seeded.")


if __name__ == "__main__":
    seed()

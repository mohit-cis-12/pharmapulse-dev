"""Feed redesign Phase 1 — create feed_views and feed_mutes.

Uses ``Base.metadata.create_all(checkfirst=True)`` for just these two tables, so
it is idempotent and safe to re-run on every ``docker compose up``.

Run with:  python scripts/create_feed_view_tables.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.database import Base, engine  # noqa: E402
from app.models.feed_view import FeedMute, FeedView  # noqa: E402


def create() -> None:
    Base.metadata.create_all(
        bind=engine, tables=[FeedView.__table__, FeedMute.__table__], checkfirst=True
    )
    print("create_feed_view_tables: feed_views, feed_mutes ready.")


if __name__ == "__main__":
    create()

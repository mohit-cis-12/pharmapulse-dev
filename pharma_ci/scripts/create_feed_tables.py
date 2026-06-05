"""Create the per-feed config tables.

The original schema ships via Alembic; these later feed-config tables are
created with ``create_all`` (idempotent — it skips tables that already exist),
which keeps them deployable without a hand-written migration.

Run with:  python scripts/create_feed_tables.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import app.models  # noqa: F401  — registers every model on Base.metadata
from app.database import Base, engine  # noqa: E402
from app.models.ai_config import AIModelConfig  # noqa: E402
from app.models.alert import ArticleAlertOutput  # noqa: E402
from app.models.chatbot import ChatbotConversation  # noqa: E402
from app.models.feed_filter import FeedFilterConfig  # noqa: E402
from app.models.feed_config import (  # noqa: E402
    AlertTopic,
    FeedAlertCriterion,
    FeedAlertFilter,
    FeedRecipient,
    KeywordRule,
)


def create() -> None:
    """Ensure every feed-config + alert-output table exists."""
    tables = [
        FeedRecipient.__table__,
        KeywordRule.__table__,
        AlertTopic.__table__,
        FeedAlertCriterion.__table__,
        FeedAlertFilter.__table__,
        ArticleAlertOutput.__table__,
        AIModelConfig.__table__,
        ChatbotConversation.__table__,
        FeedFilterConfig.__table__,
    ]
    Base.metadata.create_all(bind=engine, tables=tables)
    print(f"create_feed_tables: ensured {len(tables)} feed-config tables exist.")


if __name__ == "__main__":
    create()

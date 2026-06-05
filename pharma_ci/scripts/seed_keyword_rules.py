"""Seed starter KeywordRule rows so feeds aren't empty on first launch.

Each row of the Manage-Keywords table is one ``KeywordRule``. Its ``terms``
dict maps column -> list[str], and the row is compiled by
``app.query_builder`` into a single Google News RSS Search URL. The starter
set below gives every feed (MASH / AUD / ALD) a handful of asset-tab queries
so the pipeline produces real news the moment the stack comes up.

Idempotent: only inserts rows when the (feed_key, tab) pair has zero rows —
so a user who has already saved their own rules is never overwritten.

Run with:  python scripts/seed_keyword_rules.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import select  # noqa: E402

from app.database import SessionLocal  # noqa: E402
from app.models.feed_config import KeywordRule  # noqa: E402

# Each row = one Google News query. Multi-value cells become OR groups; the
# combination across cells is AND. Indication is omitted on the AUD/ALD rows
# because the feed_key already pins the topic — but a 2-cell row keeps the
# query selective without being too narrow.
STARTER_RULES: dict[str, list[dict]] = {
    "MASH": [
        {
            "tab": "asset",
            "terms": {
                "asset": ["Resmetirom", "Rezdiffra"],
                "indication": ["MASH", "NASH"],
            },
            "priority": "high",
            "group_no": 1,
        },
        {
            "tab": "asset",
            "terms": {
                "asset": ["Semaglutide", "Wegovy"],
                "indication": ["MASH", "NASH"],
            },
            "priority": "medium",
            "group_no": 1,
        },
        {
            "tab": "asset",
            "terms": {
                "indication": [
                    "MASH", "NASH", "steatohepatitis",
                    "metabolic dysfunction-associated steatohepatitis",
                ],
            },
            "priority": "medium",
            "group_no": 1,
        },
    ],
    "AUD": [
        {
            "tab": "asset",
            "terms": {
                "indication": [
                    "alcohol use disorder", "AUD", "alcoholism",
                ],
                "other": ["clinical trial", "FDA", "approval", "Phase 3"],
            },
            "priority": "high",
            "group_no": 1,
        },
        {
            "tab": "asset",
            "terms": {
                "asset": ["Naltrexone", "Acamprosate", "Disulfiram"],
                "indication": ["alcohol use disorder", "AUD"],
            },
            "priority": "medium",
            "group_no": 1,
        },
    ],
    "ALD": [
        {
            "tab": "asset",
            "terms": {
                "indication": [
                    "alcoholic hepatitis",
                    "alcohol-associated liver disease",
                    "alcoholic liver disease", "ALD",
                ],
            },
            "priority": "high",
            "group_no": 1,
        },
        {
            "tab": "asset",
            "terms": {
                "indication": [
                    "alcoholic hepatitis",
                    "alcohol-associated liver disease",
                ],
                "other": ["clinical trial", "Phase 3", "FDA"],
            },
            "priority": "medium",
            "group_no": 1,
        },
    ],
}


def seed() -> None:
    """Insert starter rules into any (feed_key, tab) bucket that is empty."""
    inserted = 0
    with SessionLocal() as db:
        for feed_key, rules in STARTER_RULES.items():
            for position, rule in enumerate(rules):
                # If this feed/tab already has any rules, the user has been
                # here — leave their work alone.
                existing = db.execute(
                    select(KeywordRule.id)
                    .where(
                        KeywordRule.feed_key == feed_key,
                        KeywordRule.tab == rule["tab"],
                    )
                    .limit(1)
                ).scalar_one_or_none()
                if existing is not None:
                    break
                db.add(KeywordRule(
                    feed_key=feed_key,
                    tab=rule["tab"],
                    terms=rule["terms"],
                    priority=rule["priority"],
                    group_no=rule["group_no"],
                    position=position,
                ))
                inserted += 1
        db.commit()
    print(f"seed_keyword_rules: inserted {inserted} new rule(s).")


if __name__ == "__main__":
    seed()

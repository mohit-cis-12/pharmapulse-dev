"""Backfill ArticleAIAnalysis.content_indications for already-enriched rows.

Derives the content indication deterministically from each article's title+body
(same INDICATION_TERMS vocabulary the on-topic check uses), so historical rows
stop inheriting the feed-stamped indication. Idempotent — re-running just
recomputes the same values.

Run with:  python scripts/backfill_content_indications.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import select  # noqa: E402

from app.database import SessionLocal  # noqa: E402
from app.materiality import content_indications  # noqa: E402
from app.models.article import Article  # noqa: E402
from app.models.enrichment import ArticleAIAnalysis  # noqa: E402


def run() -> None:
    with SessionLocal() as db:
        rows = db.execute(
            select(ArticleAIAnalysis, Article).join(
                Article, Article.id == ArticleAIAnalysis.article_id
            )
        ).all()
        changed = 0
        for an, art in rows:
            an.content_indications = content_indications(art.title, art.cleaned_text)
            changed += 1
        db.commit()
        print(f"backfill_content_indications: set content_indications on {changed} rows.")


if __name__ == "__main__":
    run()

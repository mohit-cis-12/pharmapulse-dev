"""Reclassify already-enriched administrative filings and recompute materiality.

The LLM occasionally labels a non-CI corporate-housekeeping filing (Nasdaq
inducement grants, 10b5-1 plans, routine equity awards) as a material event. This
re-tags them ``event_type='administrative'`` (detected from the title) and
re-scores materiality so they drop out of the leadership brief and the agent.

Idempotent. Run with:  python scripts/backfill_administrative.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import select  # noqa: E402

from app.database import SessionLocal  # noqa: E402
from app.materiality import is_administrative, score as materiality_score  # noqa: E402
from app.models.article import Article  # noqa: E402
from app.models.enrichment import ArticleAIAnalysis  # noqa: E402


def run() -> None:
    with SessionLocal() as db:
        rows = db.execute(
            select(ArticleAIAnalysis, Article).join(
                Article, Article.id == ArticleAIAnalysis.article_id
            )
        ).all()
        fixed = 0
        for an, art in rows:
            if is_administrative(art.title) and an.event_type != "administrative":
                an.event_type = "administrative"
                an.materiality = materiality_score(
                    event_type="administrative",
                    priority=getattr(an.priority, "value", an.priority),
                    source_tier=art.source_tier,
                    subject_match=an.subject_match,
                )
                fixed += 1
        db.commit()
        print(f"backfill_administrative: reclassified {fixed} administrative filing(s).")


if __name__ == "__main__":
    run()

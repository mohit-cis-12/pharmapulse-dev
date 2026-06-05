"""Backfill ``article_entities`` rows from existing AI analyses.

Articles enriched before the entity-persistence step have their entities only
as JSONB blobs on ``article_ai_analysis``. This script reconstructs an
enrichment dict from those columns and runs the same
``persist_article_entities`` the live pipeline uses — so the alias
normalization stays consistent.

Safe to re-run — ``persist_article_entities`` is delete-then-insert per
article.

Run with:
    docker compose exec api python scripts/backfill_entities.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import select  # noqa: E402

from app.database import SessionLocal  # noqa: E402
from app.entities import persist_article_entities  # noqa: E402
from app.models.enrichment import ArticleAIAnalysis  # noqa: E402


def main() -> None:
    db = SessionLocal()
    try:
        analyses = db.execute(select(ArticleAIAnalysis)).scalars().all()
        total = len(analyses)
        print(f"Backfilling entities from {total} AI analyses...")

        articles_done = 0
        entities_written = 0
        for i, an in enumerate(analyses, 1):
            enrichment = {
                "companies": an.companies,
                "products": an.products,
                "molecules": an.molecules,
                "therapy_areas": an.therapy_areas,
                "indications": an.indications,
                "geography": an.geography,
                "trial_ids": an.trial_ids,
                "regulatory_body": an.regulatory_body,
            }
            entities_written += persist_article_entities(
                db, an.article_id, enrichment, confidence=an.confidence_score
            )
            articles_done += 1
            if i % 50 == 0:
                db.commit()
                print(f"  [{i}/{total}] entities written so far: {entities_written}")
        db.commit()
        print(
            f"Backfill complete: {entities_written} entities across "
            f"{articles_done} articles."
        )
    finally:
        db.close()


if __name__ == "__main__":
    main()

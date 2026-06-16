"""Backfill embeddings for existing articles, and run Level-3 semantic dedup.

Every article that has no ``article_embeddings`` row yet is embedded; each new
embedding is then compared against earlier same-feed articles and flagged as a
duplicate when it clears the similarity threshold.

Articles are processed oldest-first so the first article of a duplicate
cluster becomes the primary and later copies link to it.

Safe to re-run — only touches articles that have no embedding yet.

Run with:
    docker compose exec api python scripts/backfill_embeddings.py
"""
from __future__ import annotations

import sys
from pathlib import Path

# Allow running as a plain script.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import select  # noqa: E402

from app.config import settings  # noqa: E402
from app.database import SessionLocal  # noqa: E402
from app.dedup import find_semantic_duplicate, mark_duplicate  # noqa: E402
from app.embeddings import embed_text, embeddings_enabled  # noqa: E402
from app.models.article import Article  # noqa: E402
from app.models.enrichment import ArticleEmbedding  # noqa: E402


def main() -> None:
    if not embeddings_enabled():
        print("OPENAI_API_KEY is not set — cannot embed. Aborting.")
        return

    db = SessionLocal()
    try:
        already = select(ArticleEmbedding.article_id)
        rows = (
            db.execute(
                select(Article)
                .where(Article.id.notin_(already))
                .order_by(Article.scraped_at.asc().nullsfirst())
            )
            .scalars()
            .all()
        )
        total = len(rows)
        print(f"Backfilling embeddings for {total} articles...")

        embedded = skipped = duplicates = 0
        for i, art in enumerate(rows, 1):
            vector = embed_text(art.cleaned_text or art.title or "")
            if vector is None:
                skipped += 1
                continue
            db.add(
                ArticleEmbedding(
                    article_id=art.id,
                    embedding=vector,
                    model_name=settings.embedding_model,
                )
            )
            embedded += 1

            dup = find_semantic_duplicate(db, art, vector)
            if dup is not None:
                primary, similarity = dup
                # Per-article ingest REPLAY (embed+dedup+fold one article at a time, batch-
                # committed) — the same single-row carve-out the live ingest uses, so
                # guard_plane stays False (the fold + inline re-DERIVE run best-effort, no
                # fleet lock). The corpus-wide re-cluster under the coordinator is
                # scripts/backfill_dedup.py.
                mark_duplicate(db, art, primary, similarity)
                duplicates += 1

            # Commit in batches so a crash doesn't lose all progress.
            if i % 25 == 0:
                db.commit()
                print(
                    f"  [{i}/{total}] embedded={embedded} "
                    f"duplicates={duplicates} skipped={skipped}"
                )
        db.commit()
        print(
            f"Backfill complete: embedded={embedded} duplicates={duplicates} "
            f"skipped={skipped} of {total}."
        )
    finally:
        db.close()


if __name__ == "__main__":
    main()

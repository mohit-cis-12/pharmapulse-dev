"""Re-embed enriched articles with the normalised AI summary and re-cluster.

Run after changing the dedup embedding input / threshold so existing articles
collapse the same way new ones now do. Three steps:

1. Undo prior *semantic* dedup (reset those duplicates back to ``processed``)
   so the feed re-clusters cleanly. URL/content-level dedup is left untouched.
2. Re-embed every ``processed`` article from its AI headline + summary
   (``app.embeddings.embed_text``) — the normalised story representation.
3. Oldest-first, find the nearest earlier same-feed article and, when it clears
   the (now looser) threshold, mark the newer one a duplicate of it.

Run with:  python scripts/backfill_dedup.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import delete, select  # noqa: E402

from app.config import settings  # noqa: E402
from app.database import SessionLocal  # noqa: E402
from app.dedup import find_semantic_duplicate, mark_duplicate  # noqa: E402
from app.embeddings import embed_text, embeddings_enabled  # noqa: E402
from app.models.article import Article, ArticleStatus, DedupLevel  # noqa: E402
from app.models.enrichment import ArticleAIAnalysis, ArticleEmbedding  # noqa: E402


def run() -> None:
    if not embeddings_enabled():
        print("backfill_dedup: no OpenAI key — embeddings disabled, nothing to do.")
        return

    with SessionLocal() as db:
        # 1. Undo prior semantic dedup so we re-cluster from scratch.
        reset = 0
        for a in db.execute(
            select(Article).where(Article.dedup_level == DedupLevel.semantic)
        ).scalars().all():
            a.status = ArticleStatus.processed
            a.duplicate_of = None
            a.dedup_level = None
            a.similarity_score = None
            reset += 1
        db.commit()

        # 2. Re-embed every processed article from its normalised summary.
        arts = db.execute(
            select(Article)
            .where(Article.status == ArticleStatus.processed)
            .order_by(Article.scraped_at.asc().nullsfirst())
        ).scalars().all()
        reembedded = 0
        for a in arts:
            an = db.execute(
                select(ArticleAIAnalysis).where(ArticleAIAnalysis.article_id == a.id)
            ).scalar_one_or_none()
            if an is not None and (an.headline or an.summary):
                text = " ".join(p for p in (an.headline, an.summary) if p)
            else:
                text = a.cleaned_text or a.title or ""
            vec = embed_text(text)
            if vec is None:
                continue
            db.execute(
                delete(ArticleEmbedding).where(ArticleEmbedding.article_id == a.id)
            )
            db.add(ArticleEmbedding(
                article_id=a.id, embedding=vec, model_name=settings.embedding_model,
            ))
            reembedded += 1
        db.commit()

        # 3. Re-cluster: oldest-first, mark each near-duplicate of its primary.
        marked = 0
        for a in db.execute(
            select(Article)
            .where(Article.status == ArticleStatus.processed)
            .order_by(Article.scraped_at.asc().nullsfirst())
        ).scalars().all():
            if a.status != ArticleStatus.processed:
                continue
            emb = db.execute(
                select(ArticleEmbedding.embedding).where(
                    ArticleEmbedding.article_id == a.id
                )
            ).scalar_one_or_none()
            if emb is None:
                continue
            dup = find_semantic_duplicate(db, a, list(emb))
            if dup is not None:
                primary, similarity = dup
                mark_duplicate(a, primary, similarity)
                marked += 1
            db.commit()

    print(
        f"backfill_dedup: reset {reset} prior, re-embedded {reembedded}, "
        f"marked {marked} cross-source duplicate(s)."
    )


if __name__ == "__main__":
    run()

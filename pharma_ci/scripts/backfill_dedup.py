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

from sqlalchemy import delete, select, text  # noqa: E402

from app.database import SessionLocal  # noqa: E402
from app.dedup import find_semantic_duplicate, mark_duplicate  # noqa: E402
from app.embeddings import (  # noqa: E402
    EMBED_DIM,
    active_model_name,
    embed_text,
    embeddings_enabled,
)
from app.fleet_coordinator import acquire_planes, register_rewrite  # noqa: E402
from app.models.article import Article, ArticleStatus, DedupLevel  # noqa: E402
from app.models.enrichment import ArticleAIAnalysis, ArticleEmbedding  # noqa: E402
from app.reconcile import reconcile_content_indications  # noqa: E402


def run() -> None:
    if not embeddings_enabled():
        print("backfill_dedup: embeddings provider not configured — nothing to do.")
        return

    # LIVE PROBE before any destructive change. embeddings_enabled() only checks
    # config (key length / ollama), NOT that the provider actually returns a
    # vector. Without this, a 429/dead-server backfill would reset prior dedup
    # then write ZERO embeddings and still print "success" — a silent no-op that
    # wipes clustering. Abort loudly instead.
    probe = embed_text("connectivity probe — FDA approves a breast cancer therapy")
    if probe is None or len(probe) != EMBED_DIM:
        print(
            "backfill_dedup: embeddings provider did NOT return a usable vector "
            f"(provider tag: {active_model_name()}) — aborting before any change. "
            "Check the embeddings profile / that the ollama server + model are up."
        )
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
                embed_input = " ".join(p for p in (an.headline, an.summary) if p)
            else:
                embed_input = a.cleaned_text or a.title or ""
            vec = embed_text(embed_input)
            if vec is None:
                continue
            db.execute(
                delete(ArticleEmbedding).where(ArticleEmbedding.article_id == a.id)
            )
            db.add(ArticleEmbedding(
                article_id=a.id, embedding=vec, model_name=active_model_name(),
            ))
            reembedded += 1
        db.commit()

        # 3. Re-cluster: oldest-first, mark each near-duplicate of its primary, FOLDING the
        #    duplicate's article_feeds membership onto the primary (G26, P2-D2). This is a
        #    CORPUS-WIDE plane-2 rewrite, so it runs UNDER the fleet coordinator holding the
        #    plane2_feeds advisory lock (the K3.01 mutex with PROMOTE) — mark_duplicate(...,
        #    guard_plane=True) asserts the lock. No db.commit() INSIDE the context: a commit
        #    can return the pinned connection to the pool and drop the session lock; we commit
        #    once after, then DERIVE the content_indications cache from the re-unioned plane via
        #    the N1.05 reconciler (plane1_array). Single transaction is fine at corpus scale.
        run = register_rewrite(
            db, "backfill_dedup_recluster", ["plane2_feeds"], requested_by="backfill_dedup"
        )
        marked = 0
        try:
            with acquire_planes(db, run):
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
                        mark_duplicate(db, a, primary, similarity, guard_plane=True)
                        marked += 1
            db.commit()   # persist the marking + link-union after the lock context
            db.execute(
                text("UPDATE corpus_rewrite_runs SET state='done', completed_at=now() WHERE id=:id"),
                {"id": run.id},
            )
            db.commit()
        except Exception:
            db.rollback()
            db.execute(text("UPDATE corpus_rewrite_runs SET state='failed' WHERE id=:id"), {"id": run.id})
            db.commit()
            raise

        # DERIVE: re-cache content_indications from the (re-unioned) article_feeds plane.
        rec = reconcile_content_indications(db, requested_by="backfill_dedup")

    print(
        f"backfill_dedup: reset {reset} prior, re-embedded {reembedded}, "
        f"marked {marked} cross-source duplicate(s); reconciled {rec.get('rows')} cache row(s)."
    )


if __name__ == "__main__":
    run()

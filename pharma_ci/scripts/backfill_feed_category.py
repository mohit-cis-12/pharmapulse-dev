"""Backfill articles.feed_category for existing rows.

For every feed article (feed_key not null), classify it into a reader-facing
feed-category bucket via ``derive_feed_category()`` using signals we already have:
its derived ``content_type``, its AI ``event_type``, its URL / publisher, and its
``Source.source_type`` when a Source row exists (Google-News-sourced articles
have none — the host/publisher heuristics carry those).

Idempotent: a plain recompute, safe to re-run. On a fresh database there are no
rows yet, so this is a no-op.

Run with:  python scripts/backfill_feed_category.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import select  # noqa: E402

from app.database import SessionLocal  # noqa: E402
from app.materiality import derive_content_type, derive_feed_category  # noqa: E402
from app.models.article import Article  # noqa: E402
from app.models.enrichment import ArticleAIAnalysis  # noqa: E402
from app.models.source import Source  # noqa: E402


def run() -> None:
    updated = 0
    counts: dict[str, int] = {}
    with SessionLocal() as db:
        rows = db.execute(
            select(Article, ArticleAIAnalysis.event_type, Source.source_type)
            .outerjoin(ArticleAIAnalysis, ArticleAIAnalysis.article_id == Article.id)
            .outerjoin(Source, Source.id == Article.source_id)
            .where(Article.feed_key.isnot(None))
        ).all()
        for art, event_type, source_type in rows:
            # content_type is normally already set (Phase-0 backfill); fall back to
            # a fresh URL-derivation if this row predates that pass.
            ctype = art.content_type or derive_content_type(art.url)
            # source_type may come back as the SourceType enum or a raw string
            # depending on the dialect's enum handling — normalise to the string.
            st = getattr(source_type, "value", source_type)
            cat = derive_feed_category(
                art.url, art.publisher, ctype, event_type, st,
            )
            art.feed_category = cat
            counts[cat] = counts.get(cat, 0) + 1
            updated += 1
        db.commit()
    dist = ", ".join(f"{k}={v}" for k, v in sorted(counts.items()))
    print(f"backfill_feed_category: {updated} articles classified. [{dist}]")


if __name__ == "__main__":
    run()

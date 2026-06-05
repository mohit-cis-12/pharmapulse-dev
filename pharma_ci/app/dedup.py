"""Level-3 deduplication — semantic (embedding) dedup.

`Plan.txt` §4.4: pharma news appears in many outlets within hours. Levels 1
(URL hash) and 2 (content hash) are applied at ingest. This module adds
Level 3 — cosine similarity over article embeddings — catching paraphrased
rewrites that the hash levels miss.

When a near-duplicate is found, the *newer* article is marked as a duplicate
of the earlier (primary) one. The inverse "seen also at" list is just a query
(`WHERE duplicate_of = <primary>`), so no extra column is needed.
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.article import Article, ArticleStatus, DedupLevel
from app.models.enrichment import ArticleEmbedding

logger = logging.getLogger(__name__)

# Cosine similarity at/above this counts as the same story (Plan.txt §4.4).
# Tuned to 0.88 because the embedding is now the NORMALISED AI summary (see
# enrich_tasks.generate_embedding): the same story across outlets clusters
# tightly there, so a slightly looser bar collapses cross-source rewrites
# without merging genuinely different stories.
SEMANTIC_DEDUP_THRESHOLD = 0.88
# Only compare against articles seen within this window — the same story
# resurfacing weeks later is rare, and the window keeps the scan fast.
_DEDUP_WINDOW_DAYS = 14


def find_semantic_duplicate(
    db: Session, article: Article, embedding: list[float]
) -> tuple[Article, float] | None:
    """Return ``(primary, similarity)`` if ``article`` duplicates an earlier one.

    Searches embeddings of *other*, non-duplicate articles in the same feed
    within the recency window, picks the nearest, and returns it only when the
    cosine similarity clears :data:`SEMANTIC_DEDUP_THRESHOLD`.
    """
    cutoff = datetime.now(timezone.utc) - timedelta(days=_DEDUP_WINDOW_DAYS)
    row = db.execute(
        select(
            Article,
            ArticleEmbedding.embedding.cosine_distance(embedding).label("dist"),
        )
        .join(ArticleEmbedding, ArticleEmbedding.article_id == Article.id)
        .where(
            Article.id != article.id,
            Article.feed_key == article.feed_key,
            Article.duplicate_of.is_(None),
            Article.status != ArticleStatus.duplicate,
            Article.scraped_at >= cutoff,
        )
        .order_by("dist")
        .limit(1)
    ).first()
    if row is None:
        return None
    primary, dist = row
    similarity = 1.0 - float(dist)
    if similarity >= SEMANTIC_DEDUP_THRESHOLD:
        return primary, similarity
    return None


def mark_duplicate(article: Article, primary: Article, similarity: float) -> None:
    """Flag ``article`` as a semantic duplicate of ``primary``.

    Sets ``status = duplicate`` so the feed API hides it; the link is kept on
    ``duplicate_of`` for audit + a future "also reported by" UI.
    """
    article.duplicate_of = primary.id
    article.dedup_level = DedupLevel.semantic
    article.similarity_score = round(similarity, 4)
    article.status = ArticleStatus.duplicate
    logger.info(
        "semantic dedup: article %s is a duplicate of %s (sim=%.4f)",
        article.id, primary.id, similarity,
    )

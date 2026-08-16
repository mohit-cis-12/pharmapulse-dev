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

from sqlalchemy import or_, select, text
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
    # Same-feed scope (P2 B2 read-switch): flag-OFF keeps the scalar surfacing feed_key
    # (byte-identical to today); flag-ON treats a candidate as same-feed when it SHARES any
    # article_feeds membership with this article (they would co-appear in that feed, so a
    # near-duplicate there is still a duplicate to collapse).
    from app.config import settings
    from app.models.article_feed import ArticleFeed
    if settings.ingest_nm_expand:
        # UNION, not replacement. The flag's purpose is to ADD candidates — "they would co-appear
        # in that feed, so a near-duplicate there is still a duplicate to collapse" — but as a
        # replacement it REMOVED almost all of them, because an article that has no
        # `article_feeds` rows yet makes the subquery empty, so nothing is comparable and dedup
        # finds no candidate at all.
        #
        # Measured on staging 2026-08-17: 79% of the last 30 days' articles (14,120 of 17,763)
        # have NO membership row, and every one of the 470 near-identical (>=0.999) alive pairs
        # had none on either side. 672 of the 697 uncollapsed pairs share the scalar feed_key, so
        # the original comparison would have caught them. The widening flag was silently disabling
        # deduplication for four articles in five.
        #
        # Keeping the scalar term as a floor means this can never be NARROWER than the behaviour
        # it was meant to extend.
        same_feed = or_(
            Article.feed_key == article.feed_key,
            Article.id.in_(
                select(ArticleFeed.article_id).where(
                    ArticleFeed.feed_key.in_(
                        select(ArticleFeed.feed_key).where(ArticleFeed.article_id == article.id)
                    )
                )
            ),
        )
    else:
        same_feed = Article.feed_key == article.feed_key
    row = db.execute(
        select(
            Article,
            ArticleEmbedding.embedding.cosine_distance(embedding).label("dist"),
        )
        .join(ArticleEmbedding, ArticleEmbedding.article_id == Article.id)
        .where(
            Article.id != article.id,
            same_feed,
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


def _union_feeds(db: Session, *, dup_id, primary_id) -> int:
    """G26 link-union (P2-D2): fold the duplicate's ``article_feeds`` memberships onto the
    surviving primary, so an indication the duplicate covered is not lost when the duplicate
    is hidden — ``article_feeds`` is the authoritative membership plane (P2). Idempotent
    (ON CONFLICT) and provenance-stamped (``matched_by='dedup_union'``); the primary keeps its
    own rows, gaining only feeds it lacked. Returns rows added."""
    res = db.execute(text(
        "INSERT INTO article_feeds (id, article_id, feed_key, matched_by, routing_basis, is_content) "
        "SELECT gen_random_uuid(), :pid, feed_key, 'dedup_union', routing_basis, is_content "
        "FROM article_feeds WHERE article_id = :did "
        # carry is_content (B4-pre2); on a feed the primary already has, UPGRADE false->true only
        # when the duplicate was a content member (so the merged story counts toward that feed's
        # about-ness). The WHERE makes an unchanged conflict a true no-op (not counted) -> the
        # rowcount stays "rows added/upgraded" and re-running is idempotent.
        "ON CONFLICT (article_id, feed_key) DO UPDATE SET is_content = true "
        "WHERE NOT article_feeds.is_content AND excluded.is_content"
    ), {"pid": str(primary_id), "did": str(dup_id)})
    return res.rowcount or 0


def _rederive_one(db: Session, *, primary_id) -> None:
    """Single-row DERIVE: re-cache the primary's ``content_indications`` from its (now-unioned)
    ``article_feeds`` membership, so the zero-diff invariant holds for the primary right after
    a fold (r4 §2f-C single-row carve-out). Mirrors the N1.05 reconciler's set+order exactly
    (``array_agg DISTINCT … ORDER BY feed_key`` WHERE ``is_content``); only touches the row if
    its array changed.

    ``is_content`` is REQUIRED here, not an optimisation — the same reason ``reconcile.py`` gives.
    ``content_indications`` is the ABOUT-ness cache (and the tenant visibility key, see
    ``app/entitlements.py``), while ``article_feeds`` also holds SURFACING-only rows a feed's
    keyword query merely discovered the article through. Without the filter this statement folded
    every surfacing feed of BOTH copies into the survivor's content set, so each dedup merge
    silently widened cross-feed membership and the article began showing in feeds it was never
    about. That drift also breaks the zero-diff invariant this function exists to preserve,
    because the bulk reconciler computes the is_content subset and this row would not match it."""
    db.execute(text(
        "UPDATE article_ai_analysis a SET content_indications = d.keys "
        "FROM (SELECT array_agg(DISTINCT feed_key ORDER BY feed_key) AS keys "
        "      FROM article_feeds WHERE article_id = :pid AND is_content) d "
        "WHERE a.article_id = :pid AND d.keys IS NOT NULL "
        "  AND a.content_indications IS DISTINCT FROM d.keys"
    ), {"pid": str(primary_id)})


def mark_duplicate(db: Session, article: Article, primary: Article, similarity: float,
                   *, guard_plane: bool = False) -> None:
    """Flag ``article`` as a semantic duplicate of ``primary`` and FOLD its membership.

    Sets ``status = duplicate`` so the feed API hides it; the link is kept on
    ``duplicate_of`` for audit + a future "also reported by" UI.

    G26 link-union (P2-D2): the duplicate's ``article_feeds`` rows are unioned onto the primary
    (the surviving story). This is a ``plane2_feeds`` write. A CORPUS-WIDE caller (the re-embed
    / dedup sweep, ``scripts/backfill_dedup.py``) must hold the plane lock and pass
    ``guard_plane=True`` (the K3.01 mutex with PROMOTE, r4 §2c) — it leaves the cache to the
    N1.05 reconciler it runs afterward. The per-article INGEST path is the single-row carve-out
    (``guard_plane=False``): it unions AND inline-re-DERIVEs the primary's ``content_indications``
    cache so the just-deduped primary stays gate-consistent without waiting for a batch reconcile,
    best-effort (a fold hiccup must never fail enrichment)."""
    article.duplicate_of = primary.id
    article.dedup_level = DedupLevel.semantic
    article.similarity_score = round(similarity, 4)
    article.status = ArticleStatus.duplicate
    logger.info(
        "semantic dedup: article %s is a duplicate of %s (sim=%.4f)",
        article.id, primary.id, similarity,
    )
    # Persist the marking in the outer txn BEFORE the (savepoint-isolated) fold, so a fold
    # rollback can never revert the duplicate flag.
    db.flush()

    if guard_plane:
        # corpus-wide caller: must hold the plane lock; the reconciler re-DERIVEs the cache.
        from app.fleet_coordinator import assert_holds_plane
        assert_holds_plane(db, "plane2_feeds")
        _union_feeds(db, dup_id=article.id, primary_id=primary.id)
    else:
        # ingest carve-out: union + inline single-row re-DERIVE, isolated + best-effort.
        try:
            with db.begin_nested():
                _union_feeds(db, dup_id=article.id, primary_id=primary.id)
                _rederive_one(db, primary_id=primary.id)
        except Exception as exc:  # noqa: BLE001
            logger.warning(
                "dedup link-union fold failed (primary=%s dup=%s): %s",
                primary.id, article.id, exc,
            )

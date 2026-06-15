"""Read-path over the ``article_feeds`` membership plane (P2-A1/A2 / N1.05 plane authority).

``article_feeds`` is the AUTHORITATIVE indication-membership plane in P2: the rule-matcher
PROMOTES matches into it, and the N1.05 reconciler DERIVES ``ArticleAIAnalysis.content_indications[]``
from it (mechanism #2, r4-fleet-coordinator.md §2c). These accessors are the read side —
the single place call-sites read membership from the authoritative plane, so the eventual
switch from the derived ``content_indications[]`` cache to authoritative ``article_feeds``
reads happens here, not scattered across endpoints (the same single-accessor discipline as
``app/indications.py``). The PROMOTE/DERIVE WRITERS land in build-order items 2.4/2.5.
"""
from __future__ import annotations

from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.models.article_feed import ArticleFeed
from app.models.trial_indication import TrialIndication

_PROMOTE_BASIS = "content_scan"   # routing_basis for content-derived (PROMOTE) memberships


def promote_article_feeds(db: Session, article_id, feed_keys) -> int:
    """PROMOTE one article's content-derived membership into the authoritative
    ``article_feeds`` plane (P2-2.4). This is the SINGLE-ROW ingest carve-out (mechanism #2
    / r4-fleet-coordinator.md:134) — NOT a fleet rewrite, so no plane lock: the ingest path
    calls it per article. Replaces this article's ``content_scan`` rows with the current
    FK-valid ``feed_keys`` (so re-enrich updates membership), preserving any other-basis rows
    (keyword_rule/manual). FK-safe (only keys present in ``therapy_areas`` are inserted) +
    idempotent (ON CONFLICT). Returns rows inserted. Caller should isolate in a SAVEPOINT —
    article_feeds is not authoritative yet, so a hiccup must never fail ingestion."""
    db.execute(
        text("DELETE FROM article_feeds WHERE article_id = :aid AND routing_basis = :b"),
        {"aid": str(article_id), "b": _PROMOTE_BASIS},
    )
    keys = [k for k in (feed_keys or []) if k]
    if not keys:
        return 0
    res = db.execute(
        text(
            "INSERT INTO article_feeds (id, article_id, feed_key, matched_by, routing_basis) "
            "SELECT gen_random_uuid(), :aid, k, 'enrich_promote', :b "
            "FROM unnest(CAST(:keys AS text[])) AS k "
            "JOIN therapy_areas ta ON ta.key = k "
            "ON CONFLICT (article_id, feed_key) DO NOTHING"
        ),
        {"aid": str(article_id), "b": _PROMOTE_BASIS, "keys": keys},
    )
    return res.rowcount or 0


def feed_keys_for(db: Session, article_id) -> list[str]:
    """The distinct indication feed keys an article is a member of (authoritative plane),
    sorted alphabetically by key. Empty when the article has no membership row yet.

    The alphabetical sort is the CANONICAL ``content_indications[]`` order: it matches the
    N1.05 bulk reconciler (``app/reconcile.py`` — ``array_agg(... ORDER BY feed_key)``), so
    the single-row ingest DERIVE (workers/enrich_tasks.py) and the batch DERIVE agree on
    BOTH set and order and never churn each other. Readers that surface a "primary"
    element (e.g. ``brief._first_indication``'s ``eff[0]``) therefore see the first key
    alphabetically — the stable canonical member, not a priority pick (priority ordering of
    the "primary" would be a separate brief-side decision, deliberately out of scope here)."""
    rows = db.execute(
        select(ArticleFeed.feed_key)
        .where(ArticleFeed.article_id == article_id)
        .distinct()
    ).scalars().all()
    return sorted(k for k in rows if k)


def member_article_ids(db: Session, feed_key: str) -> list:
    """Distinct article ids that are members of ``feed_key`` (authoritative membership)."""
    return list(db.execute(
        select(ArticleFeed.article_id)
        .where(ArticleFeed.feed_key == feed_key)
        .distinct()
    ).scalars().all())


def member_count(db: Session, feed_key: str) -> int:
    """How many distinct articles are members of ``feed_key`` — the authoritative
    membership count (the basis P1-C9 will switch to once the DERIVE reconciler is live)."""
    return int(db.execute(
        select(func.count(func.distinct(ArticleFeed.article_id)))
        .where(ArticleFeed.feed_key == feed_key)
    ).scalar_one())


# ── trial membership (P2-A7) — the multi-indication plane for landscape trials ──
def indications_for_trial(db: Session, nct_id: str) -> list[str]:
    """The distinct indications a trial covers (the authoritative trial-membership plane),
    sorted. Supersedes the single ``LandscapeTrial.indication`` scalar. Empty when the
    trial has no membership row yet."""
    rows = db.execute(
        select(TrialIndication.indication)
        .where(TrialIndication.nct_id == nct_id)
        .distinct()
    ).scalars().all()
    return sorted(k for k in rows if k)


def trial_ncts_in_indication(db: Session, indication: str) -> list[str]:
    """Distinct trial NCT ids that are members of ``indication`` (authoritative plane)."""
    return list(db.execute(
        select(TrialIndication.nct_id)
        .where(TrialIndication.indication == indication)
        .distinct()
    ).scalars().all())


def trial_nct_subquery_for(indications):
    """A correlated-safe subquery of ``nct_id``s that are members of ANY of ``indications`` on
    the AUTHORITATIVE ``trial_indications`` plane — the building block for scoping/filtering
    ``LandscapeTrial`` by the plane instead of the retired 1:1 ``LandscapeTrial.indication``
    scalar (P2 "retire the 1:1"). Callers wrap it: ``LandscapeTrial.nct_id.in_(...)``. A trial
    with no membership row is (correctly) not selected — the plane is the authority, so a trial
    that is not a member of any entitled indication is not visible to a scoped tenant."""
    return (
        select(TrialIndication.nct_id)
        .where(TrialIndication.indication.in_(list(indications)))
    )

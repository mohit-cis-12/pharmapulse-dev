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

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.article_feed import ArticleFeed
from app.models.trial_indication import TrialIndication


def feed_keys_for(db: Session, article_id) -> list[str]:
    """The distinct indication feed keys an article is a member of (authoritative plane),
    sorted. Empty when the article has no membership row yet."""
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

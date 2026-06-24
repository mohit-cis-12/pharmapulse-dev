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

import uuid

from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.models.article_feed import ArticleFeed
from app.models.trial_indication import TrialIndication

_PROMOTE_BASIS = "content_scan"   # routing_basis for content-derived (PROMOTE) memberships


def _as_uuid_or_none(value) -> str | None:
    """Return ``str(value)`` iff it parses as a UUID, else ``None``.

    ``article_feeds.matched_rule_id`` is a UUID column, but not every rule that
    surfaces an article has a UUID id: the supplementary include-keywords
    Google query emits the synthetic marker ``"include-keywords"`` (see
    ``query_builder.feed_queries``). Coercing a non-UUID id to NULL keeps the
    provenance optional instead of aborting the whole INSERT — and the rolled-back
    transaction was silently dropping every article in that fetch_feed run.
    """
    if not value:
        return None
    try:
        return str(uuid.UUID(str(value)))
    except (ValueError, AttributeError, TypeError):
        return None


def promote_article_feeds(db: Session, article_id, feed_keys) -> int:
    """PROMOTE one article's content-derived membership into the authoritative ``article_feeds``
    plane (P2-2.4), maintaining the ``is_content`` about-ness flag (B4-pre2). ``feed_keys`` is the
    article's CONTENT membership (the content scan result). The SINGLE-ROW ingest carve-out
    (mechanism #2 / r4-fleet-coordinator.md:134) — NOT a fleet rewrite, so no plane lock.

    Three steps: (1) UPSERT each content feed with ``is_content=true`` — this creates a
    ``content_scan`` row where the feed has none, OR flips an existing SURFACING ``keyword_rule``
    row's ``is_content`` to true for a feed that is BOTH surfacing and content (the case a single
    ``routing_basis`` cannot encode); (2) DEMOTE (``is_content=false``) any of the article's rows
    whose feed is no longer a content feed (re-enrich narrowed the scan, or it went off-topic);
    (3) DELETE content-origin (``content_scan``) rows that are no longer content — a content_scan
    row exists ONLY for content membership, so once demoted it is dead; ``keyword_rule``/
    ``source_crawl`` SURFACING rows are NEVER deleted here (they persist as surfacing members,
    just with ``is_content=false``).

    ``feed_keys_for`` (the FULL membership) is UNCHANGED by this — only ``is_content`` (the
    content-vs-surfacing discriminator the about-ness readers use) is tracked. BYTE-IDENTICAL to
    the pre-B4-pre2 PROMOTE when the article has no surfacing rows (flag-off / today): the net
    ``content_scan`` row set is exactly ``feed_keys``, all ``is_content=true``. FK-safe (only keys
    in ``therapy_areas``). Returns content feeds marked. Caller should isolate in a SAVEPOINT —
    a hiccup must never fail ingestion."""
    aid = str(article_id)
    keys = [k for k in (feed_keys or []) if k]
    marked = 0
    if keys:
        res = db.execute(
            text(
                "INSERT INTO article_feeds (id, article_id, feed_key, matched_by, routing_basis, is_content) "
                "SELECT gen_random_uuid(), :aid, k, 'enrich_promote', :b, true "
                "FROM unnest(CAST(:keys AS text[])) AS k "
                "JOIN therapy_areas ta ON ta.key = k "
                "ON CONFLICT (article_id, feed_key) DO UPDATE SET is_content = true"
            ),
            {"aid": aid, "b": _PROMOTE_BASIS, "keys": keys},
        )
        marked = res.rowcount or 0
    # (2) demote feeds no longer classified as content (empty keys -> demote ALL: off-topic article)
    db.execute(
        text(
            "UPDATE article_feeds SET is_content = false "
            "WHERE article_id = :aid AND is_content AND NOT (feed_key = ANY(CAST(:keys AS text[])))"
        ),
        {"aid": aid, "keys": keys},
    )
    # (3) drop content-origin rows that are no longer content (surfacing rows survive, demoted)
    db.execute(
        text("DELETE FROM article_feeds WHERE article_id = :aid AND routing_basis = :b AND NOT is_content"),
        {"aid": aid, "b": _PROMOTE_BASIS},
    )
    return marked


def feed_membership_clause(article_model, feed_key, *, content_only: bool = True):
    """B2 read-switch (P2 expansion): a WHERE predicate selecting ``article_model`` rows that
    are members of ``feed_key``. Branches on ``INGEST_NM_EXPAND``:
      - ON  → reads the AUTHORITATIVE ``article_feeds`` plane. With ``content_only`` (the default),
              it selects ONLY rows the content scan classified as ABOUT this feed (``is_content``),
              so a shared source's surfacing-only row never places an off-topic article in the feed
              (the cross-feed leak fix). Pass ``content_only=False`` for an explicit firehose view
              that also shows surfacing memberships.
      - OFF → keeps the scalar ``article_model.feed_key`` column — BYTE-IDENTICAL to today.
    ``article_model`` is the ``Article`` ORM class (or an alias)."""
    from app.config import settings
    if settings.ingest_nm_expand:
        conds = [ArticleFeed.feed_key == feed_key]
        if content_only:
            conds.append(ArticleFeed.is_content.is_(True))
        return article_model.id.in_(
            select(ArticleFeed.article_id).where(*conds)
        )
    return article_model.feed_key == feed_key


def attach_article_to_feeds(db: Session, article_id, matches) -> int:
    """Attach one article to N indication feeds on the authoritative ``article_feeds`` plane
    (P2-B3 — the shared N:M write helper for all ingestion paths). ``matches`` is a list of
    dicts, each: ``{"feed_key" (req), "routing_basis" (req), "matched_by"?, "keyword_priority"?,
    "keyword_group"?, "matched_rule_id"?}``.

    INSERT-only (UNLIKE ``promote_article_feeds``, which DELETEs+reinserts its ``content_scan``
    cohort) + idempotent (``ON CONFLICT (article_id, feed_key) DO NOTHING``) + FK-safe (the
    ``WHERE ta.key`` insert-select only lands keys present in ``therapy_areas``), so it never
    disturbs another ``routing_basis`` cohort — the keyword_rule/source_crawl attach and the
    content_scan PROMOTE coexist by basis. Makes NO network call (B8 invariant). Returns rows
    inserted. NOT YET WIRED to any ingestion path (callers land in B4 / the B3 expansion);
    until then this is a dormant, unit-proven helper and writes NO new rows in production."""
    inserted = 0
    for m in matches or []:
        fk = (m.get("feed_key") or "").strip()
        if not fk:
            continue
        rb = m.get("routing_basis")
        mr = m.get("matched_rule_id")
        res = db.execute(
            text(
                "INSERT INTO article_feeds (id, article_id, feed_key, matched_by, routing_basis, "
                "  keyword_priority, keyword_group, matched_rule_id, is_content) "
                # is_content=false: a surfacing attach is NOT a content feed unless PROMOTE marks it
                # (a 'both' feed gets is_content=true when enrich PROMOTE upserts its content scan).
                "SELECT gen_random_uuid(), :aid, :fk, :mb, :rb, :kp, :kg, :mr, false "
                "FROM therapy_areas ta WHERE ta.key = :fk "
                "ON CONFLICT (article_id, feed_key) DO NOTHING"
            ),
            {
                "aid": str(article_id), "fk": fk,
                "mb": m.get("matched_by") or rb, "rb": rb,
                "kp": m.get("keyword_priority"), "kg": m.get("keyword_group"),
                "mr": _as_uuid_or_none(mr),
            },
        )
        inserted += res.rowcount or 0
    return inserted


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


def content_feed_keys_for(db: Session, article_id) -> list[str]:
    """The CONTENT feed keys an article is a member of (its ABOUT-NESS), sorted — the subset of
    ``feed_keys_for`` WHERE ``is_content`` (the content scan classified the feed). This is the
    signal the about-ness readers need (S012 landscape asset-buzz, the by-indication tallies, the
    brief primary indication), DISTINCT from ``feed_keys_for`` (the FULL surfacing∪content
    membership = decision-B ``content_indications``). Pre-expansion (today, flag-off) every
    membership row is content_scan/is_content, so this == ``feed_keys_for``; post-expansion it
    EXCLUDES the surfacing-only feeds (the S012 fix)."""
    rows = db.execute(
        select(ArticleFeed.feed_key)
        .where(ArticleFeed.article_id == article_id, ArticleFeed.is_content.is_(True))
        .distinct()
    ).scalars().all()
    return sorted(k for k in rows if k)


def content_feed_keys_bulk(db: Session, article_ids) -> dict:
    """Batched :func:`content_feed_keys_for` — ``{article_id: [sorted content feed keys]}`` for many
    articles in ONE query (so a per-row reader loop doesn't N+1). Articles with no content
    membership are absent (callers default to ``[]``)."""
    ids = [str(i) for i in (article_ids or []) if i]
    if not ids:
        return {}
    rows = db.execute(
        select(ArticleFeed.article_id, ArticleFeed.feed_key)
        .where(ArticleFeed.article_id.in_(ids), ArticleFeed.is_content.is_(True))
        .distinct()
    ).all()
    out: dict = {}
    for aid, fk in rows:
        if fk:
            out.setdefault(str(aid), []).append(fk)   # str-keyed: callers look up by str(article_id)
    for aid in out:
        out[aid].sort()
    return out


def content_member_subquery(keys):
    """A subquery of ``article_id``s that are CONTENT members (``is_content``) of ANY of ``keys`` —
    the about-ness analogue of a feed-membership test, for set-based SQL readers (landscape asset
    buzz, RAG retrieval). Caller wraps it: ``Article.id.in_(...)`` / ``ArticleEntity.article_id.in_(
    ...)``. Excludes surfacing-only memberships, so an article that merely SURFACED in a feed does
    not count as being ABOUT it (the S012 anti-inflation invariant, preserved post-expansion)."""
    return (
        select(ArticleFeed.article_id)
        .where(ArticleFeed.is_content.is_(True), ArticleFeed.feed_key.in_(list(keys)))
    )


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


def indications_for_trials_bulk(db: Session, ncts) -> dict:
    """Batched :func:`indications_for_trial` — ``{nct_id: [sorted indications]}`` for many trials in
    ONE query (so a per-trial display loop doesn't N+1). Trials with no membership row are absent
    (callers fall back to the legacy ``LandscapeTrial.indication`` scalar). Used by the retire-1:1
    DISPLAY reads (landscape asset indications, investigator-profile roll-up) to read the
    authoritative ``trial_indications`` plane instead of the scalar — behavior-preserving while the
    plane is seeded 1:1, multi-indication-correct once routing populates it."""
    keys = [n for n in (ncts or []) if n]
    if not keys:
        return {}
    rows = db.execute(
        select(TrialIndication.nct_id, TrialIndication.indication)
        .where(TrialIndication.nct_id.in_(keys))
        .distinct()
    ).all()
    out: dict = {}
    for nct, ind in rows:
        if ind:
            out.setdefault(nct, []).append(ind)
    for nct in out:
        out[nct].sort()
    return out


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

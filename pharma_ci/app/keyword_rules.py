"""Cached read-path over the per-feed ``keyword_rules`` (the analyst "strings"), shared by
every ingestion path so the SAME strings route Google-News discovery, FreshRSS matching AND
scraped/listing content.

``rules_by_feed`` returns ``{feed_key: [rule, …]}`` for all ENABLED feeds, each list sorted
high→medium→low (the first-match order ``query_builder.match_entry_to_rules`` expects). It is
cached via the registry-versioned TTL cache in ``app.indications`` (same invalidation: a
keyword-rule write bumps the registry version → all processes drop the stale read within ~1s,
30s TTL backstop). The CACHE holds plain JSON-safe dicts (never ORM rows, per the
``app.indications`` cache contract); ``rules_by_feed`` rehydrates them to lightweight
duck-typed objects exposing ``.terms/.priority/.group_no/.id`` — the only attributes the
matcher reads.

``feeds_for_text`` answers "which feeds' strings does this article qualify?" — the routing
signal we union into ``app.materiality.tag_indications``. ``rules_for_text`` answers the same
question but hands back the matched rule ROW, which is what carries the analyst's priority; the
enrich worker inherits the band from it verbatim.
"""
from __future__ import annotations

from types import SimpleNamespace

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.indications import _cached, get_enabled_keys
from app.models.feed_config import KeywordRule
from app.query_builder import match_entry_to_all_feeds

_PRANK = {"high": 0, "medium": 1, "low": 2}


def band_rank(priority: str | None) -> int:
    """Sort key ordering rule rows high → medium → low, unknown/unset last.

    ``match_entry_to_all_feeds`` returns the FIRST rule that matches within each feed's list, so
    this sort is what makes "the strongest matching row wins" true. Keep it as the one definition
    — an unsorted list handed to the matcher silently makes list order decide an article's band.
    """
    return _PRANK.get((priority or "").lower(), 3)


def _by_feed_plain(db: Session) -> dict[str, list[dict]]:
    """Cached plain-dict view of all enabled feeds' keyword rules (JSON-safe for the cache)."""
    def fetch() -> dict[str, list[dict]]:
        enabled = set(get_enabled_keys(db))
        # `active` is filtered HERE, on the matching path, which is the difference between this
        # column and `discovery_eligible` above it. An indication pack that retires a rule must
        # stop that rule qualifying articles, or "deactivation" would only stop it fetching and
        # the retired vocabulary would keep banding a client's feed forever.
        rows = db.execute(
            select(KeywordRule.feed_key, KeywordRule.id, KeywordRule.terms,
                   KeywordRule.priority, KeywordRule.group_no)
            .where(KeywordRule.active.is_(True))
        ).all()
        out: dict[str, list[dict]] = {}
        for fk, rid, terms, prio, grp in rows:
            if fk not in enabled:
                continue
            out.setdefault(fk, []).append(
                {"id": str(rid), "terms": terms or {}, "priority": prio, "group_no": grp}
            )
        for fk in out:
            out[fk].sort(key=lambda r: band_rank(r["priority"]))
        return out
    return _cached("kwrules:by_feed", fetch)


def rules_by_feed(db: Session) -> dict[str, list[SimpleNamespace]]:
    """``{feed_key: [rule, …]}`` for all enabled feeds, sorted high→med→low. Rehydrated from the
    plain-dict cache to objects the matcher can read (``.terms/.priority/.group_no/.id``)."""
    return {
        fk: [SimpleNamespace(**r) for r in rs]
        for fk, rs in _by_feed_plain(db).items()
    }


def rules_for_text(
    db: Session, title: str | None, body: str | None = None, entities=None
) -> dict[str, SimpleNamespace]:
    """``{feed_key: matched_rule}`` — the enabled feeds whose keyword STRINGS this article
    qualifies, **and the rule row that qualified it**.

    Because ``rules_by_feed`` sorts each feed's rules high→medium→low and
    ``match_entry_to_all_feeds`` takes the FIRST match per feed, the rule returned here is always
    the highest-priority row the article matched in that feed. That is what makes "the strongest
    matching row wins" the natural semantics of analyst-set priority — it is the existing sort
    order, not a new tie-break.

    ``{}`` when nothing qualifies (off-topic → not routed, and under the analyst-priority model,
    not surfaced at all).
    """
    text = f"{title or ''} {body or ''}".strip()
    if not text:
        return {}
    rbf = rules_by_feed(db)
    if not rbf:
        return {}
    # Re-assert the band sort here rather than trusting the cache layer to have done it. The
    # matcher returns the first hit per feed, so an unsorted list would quietly let list order —
    # not the analyst's priority — decide the article's band.
    rbf = {fk: sorted(rs, key=lambda r: band_rank(r.priority)) for fk, rs in rbf.items()}
    matched = match_entry_to_all_feeds(text, rbf, entities=entities)
    enabled = set(get_enabled_keys(db))
    return {fk: rule for fk, rule in matched.items() if fk in enabled}


def topical_terms_for(db: Session, feed_key: str) -> tuple[str, ...]:
    """Every ``asset`` / ``trial_acronym`` term the analyst has written for one feed — that feed's
    TRACKED-ENTITY vocabulary, flattened across all its rules.

    This is deliberately the same column set ``query_builder.match_entry_to_rules`` calls topical
    for ``strict_topic_match`` (``indication`` is excluded here because it is the disease vocabulary
    ``indications.keyword_terms_for`` already supplies — this accessor answers the complementary
    question "does the article name something we TRACK?", not "does it mention the disease?").

    Used by :func:`app.materiality.is_subject` to tell a genuine article about a tracked drug from a
    passing mention of the disease. Cached on the same registry-versioned key as the rules
    themselves, so an analyst's keyword edit invalidates it within ~1s.
    """
    fk = (feed_key or "").strip().upper()
    if not fk:
        return ()

    def fetch() -> tuple[str, ...]:
        from app.query_builder import _clean_terms
        out: list[str] = []
        for rule in _by_feed_plain(db).get(fk, []):
            terms = rule.get("terms") or {}
            if not isinstance(terms, dict):
                continue
            for column in ("asset", "trial_acronym"):
                out.extend(_clean_terms(terms.get(column)))
        # De-dupe case-insensitively, keep first spelling. The >=4-char floor is the matcher's
        # (query_builder._term_pattern) — a shorter term can never hit, so carrying it here would
        # only inflate the loop.
        seen: dict[str, str] = {}
        for t in out:
            if t and len(t) >= 4:
                seen.setdefault(t.lower(), t)
        return tuple(seen.values())

    return _cached(f"kwrules:topical:{fk}", fetch)


def topical_feeds_for_text(db: Session, title: str | None, body: str | None = None,
                           entities=None) -> set[str]:
    """Feeds where a TOPICAL column (asset / indication / trial acronym) hit, ignoring the AND.

    The ADMISSION test. Deliberately weaker than :func:`rules_for_text`, which stays the BAND test —
    see ``query_builder.topical_hit`` for why the two must differ.
    """
    from app.query_builder import topical_hit
    text = f"{title or ''} {body or ''}".strip()
    if not text:
        return set()
    return {
        fk for fk, rules in rules_by_feed(db).items()
        if topical_hit(text, rules, entities=entities)
    }


def feeds_for_text(db: Session, title: str | None, body: str | None = None,
                   entities=None) -> list[str]:
    """The enabled feed keys whose keyword STRINGS this article qualifies — the routing signal
    unioned into ``app.materiality.tag_indications``. Thin view over :func:`rules_for_text`; use
    that one when you also need the matched rule (e.g. to inherit its priority)."""
    return list(rules_for_text(db, title, body, entities=entities))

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
signal we union into ``app.materiality.tag_indications``.
"""
from __future__ import annotations

from types import SimpleNamespace

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.indications import _cached, get_enabled_keys
from app.models.feed_config import KeywordRule
from app.query_builder import match_entry_to_all_feeds

_PRANK = {"high": 0, "medium": 1, "low": 2}


def _by_feed_plain(db: Session) -> dict[str, list[dict]]:
    """Cached plain-dict view of all enabled feeds' keyword rules (JSON-safe for the cache)."""
    def fetch() -> dict[str, list[dict]]:
        enabled = set(get_enabled_keys(db))
        rows = db.execute(
            select(KeywordRule.feed_key, KeywordRule.id, KeywordRule.terms,
                   KeywordRule.priority, KeywordRule.group_no)
        ).all()
        out: dict[str, list[dict]] = {}
        for fk, rid, terms, prio, grp in rows:
            if fk not in enabled:
                continue
            out.setdefault(fk, []).append(
                {"id": str(rid), "terms": terms or {}, "priority": prio, "group_no": grp}
            )
        for fk in out:
            out[fk].sort(key=lambda r: _PRANK.get((r["priority"] or "low"), 3))
        return out
    return _cached("kwrules:by_feed", fetch)


def rules_by_feed(db: Session) -> dict[str, list[SimpleNamespace]]:
    """``{feed_key: [rule, …]}`` for all enabled feeds, sorted high→med→low. Rehydrated from the
    plain-dict cache to objects the matcher can read (``.terms/.priority/.group_no/.id``)."""
    return {
        fk: [SimpleNamespace(**r) for r in rs]
        for fk, rs in _by_feed_plain(db).items()
    }


def feeds_for_text(db: Session, title: str | None, body: str | None = None) -> list[str]:
    """The enabled feed keys whose keyword STRINGS this article qualifies (first match per feed,
    via ``match_entry_to_all_feeds`` — honours the ``strict_topic_match`` precision gate). ``[]``
    when nothing qualifies (off-topic → not routed)."""
    text = f"{title or ''} {body or ''}".strip()
    if not text:
        return []
    rbf = rules_by_feed(db)
    if not rbf:
        return []
    matched = match_entry_to_all_feeds(text, rbf)
    enabled = set(get_enabled_keys(db))
    return [fk for fk in matched if fk in enabled]

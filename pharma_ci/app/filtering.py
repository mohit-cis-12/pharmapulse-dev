"""Central news-filter helpers — shared by both ingestion paths.

Reads the per-feed :class:`FeedFilterConfig` and applies the user-tunable
filter knobs (include / exclude keywords, blocked publishers, recency window).
Keyword matching reuses the word-boundary regex from ``query_builder`` so the
filter behaves consistently with the keyword-rule matcher.
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from urllib.parse import urlparse

from sqlalchemy.orm import Session

from app.models.feed_fetch_state import FeedFetchState
from app.models.feed_filter import FeedFilterConfig
from app.models.source_allowlist import SourceAllowlist
from app.query_builder import _term_pattern

logger = logging.getLogger(__name__)

# Default publisher blocklist — domains that are never pharma news. Used as the
# code default and to seed each feed's editable blocked_publishers list.
DEFAULT_BLOCKED_PUBLISHERS: list[str] = [
    # Social / video / community
    "youtube.com", "youtu.be",
    "instagram.com", "facebook.com", "fb.com",
    "twitter.com", "x.com", "t.co",
    "tiktok.com", "pinterest.com",
    "reddit.com", "old.reddit.com",
    "quora.com", "medium.com",
    # E-commerce / marketplaces
    "ebay.com", "ubuy.", "amazon.",
    "etsy.com", "alibaba.com", "aliexpress.com",
    "craigslist.org",
    # Job boards / classifieds
    "indeed.com", "linkedin.com/jobs",
    "glassdoor.com", "monster.com",
    # Document / file aggregators
    "studocu.com", "scribd.com", "academia.edu",
    "issuu.com", "slideshare.net",
    # Supplement / muscle / lifestyle blogs that surface drug-code noise
    "peptidesuppliers.org", "cyklmuscle.com", "peptides279.com",
    "halflife-labs.com", "biaxol.com",
    # Obituary + general-interest aggregators that incidentally match terms
    "legacy.com", "nairaland.com", "mashable.com",
    "thedailymash.co.uk", "dailymash.co.uk", "simota.com", "digicelgroup.com",
    # Auto-parts / unrelated commerce pulled in by short codes
    "sterisorder.com",
    # Fantasy sports + property listings — collide with short asset codes
    "fantasypros.com", "espc.com", "semaxpolska.com",
    # Research-paper aggregators (we want news, not source PubMed entries)
    "journals.plos.org", "ahajournals.org",
]
DEFAULT_RECENCY_HOURS = 24

# Default trusted-source allowlist — the curated set of publishers we trust as
# primary, original sources. When the allowlist is enabled, ingestion keeps
# ONLY articles matching one of these (by URL host or publisher name); every
# syndicated / reiterated copy from an untrusted aggregator is dropped before
# AI enrichment. Patterns are lowercase substrings. This is the seed list —
# it is fully editable from the in-app "Trusted sources" screen.
DEFAULT_ALLOWED_PUBLISHERS: list[str] = [
    # Newswires / press-release distributors — companies issue here first.
    "prnewswire.com", "globenewswire.com", "businesswire.com",
    "accesswire.com", "newsfilecorp.com", "prweb.com",
    "pr newswire", "globe newswire", "business wire",
    # Google Alert RSS feeds in FreshRSS — keyword-targeted alerts (e.g.
    # "Resmetirom", "NASH OR NAFLD"). The alert query itself is the
    # relevance signal, so we trust them through; the URL blocklist still
    # filters out the worst aggregator outlets they pull from.
    "google alert",
    # Regulators.
    "fda.gov", "ema.europa.eu", "mhra.gov.uk", "pmda.go.jp",
    "hc-sc.gc.ca", "canada.ca", "tga.gov.au", "swissmedic.ch",
    "nmpa.gov.cn", "cdsco.gov.in", "who.int", "ec.europa.eu",
    # Clinical-trial registries.
    "clinicaltrials.gov", "clinicaltrialsregister.eu", "euclinicaltrials.eu",
    # Curated pharma trade press — outlets that do original reporting.
    "fiercebiotech.com", "fiercepharma.com", "endpts.com",
    "statnews.com", "biopharmadive.com", "pharmavoice.com",
    # Company IR / newsroom sites for tracked companies (the ir./investor.
    # subdomain heuristic in is_allowed_publisher covers the long tail).
    "madrigalpharma.com", "novonordisk.com", "lilly.com", "gilead.com",
    "roche.com", "boehringer-ingelheim.com", "viking-therapeutics.com",
    "akerotx.com", "89bio.com",
]

# Host subdomain labels that indicate a company investor-relations / newsroom
# page — auto-allowed so the allowlist doesn't need every company domain.
_IR_SUBDOMAINS = {"ir", "investor", "investors"}


def load_allowlist(db: Session) -> dict:
    """Return the global trusted-source allowlist, or code defaults."""
    row = db.get(SourceAllowlist, 1)
    if row is None:
        return {
            "enabled": False,
            "patterns": list(DEFAULT_ALLOWED_PUBLISHERS),
        }
    return {
        "enabled": bool(row.enabled),
        "patterns": list(row.patterns or []),
    }


def is_allowed_publisher(
    url: str, publisher_name: str | None, patterns: list[str]
) -> bool:
    """True if an article should pass the trusted-source allowlist.

    Matches when any pattern is a substring of the URL or the publisher
    display name, or when the URL host's first label is an investor-relations
    subdomain (ir./investor./investors.).
    """
    low_url = (url or "").lower()
    low_pub = (publisher_name or "").lower()
    for p in patterns:
        p = (p or "").strip().lower()
        if p and (p in low_url or (low_pub and p in low_pub)):
            return True
    # Generic company-IR catch-all.
    host = urlparse(low_url).hostname or ""
    first_label = host.split(".", 1)[0] if host else ""
    return first_label in _IR_SUBDOMAINS


def _normalize_filter_config(raw: dict) -> dict:
    """Coerce a filter-config dict (from a row or the resolver) to the canonical shape/defaults."""
    return {
        "include_keywords": list(raw.get("include_keywords") or []),
        "exclude_keywords": list(raw.get("exclude_keywords") or []),
        "blocked_publishers": list(raw.get("blocked_publishers") or []),
        "recency_hours": raw.get("recency_hours") or DEFAULT_RECENCY_HOURS,
        "ai_relevance_enabled": bool(raw.get("ai_relevance_enabled")),
    }


def load_filter_config(db: Session, feed_key: str) -> dict:
    """Return the active filter config for a feed, or code defaults.

    P3: when CONFIG_TEMPLATE_ENABLED and the feed has a class template, the effective config is read
    through config_resolver.resolve (class ⊕ overrides) instead of the raw FeedFilterConfig row —
    byte-identical to the legacy read (proven by tests/test_filter_config_consumer.py). A feed with no
    class template (resolve → None) always keeps the legacy raw-row path below.
    """
    from app.config import settings  # local import: avoid import cost on the hot filter path

    if settings.config_template_enabled:
        from app.config_resolver import resolve
        resolved = resolve(db, feed_key, "filter_config")
        if resolved is not None:
            return _normalize_filter_config(resolved)

    row = db.get(FeedFilterConfig, feed_key)
    if row is None:
        return {
            "include_keywords": [],
            "exclude_keywords": [],
            "blocked_publishers": list(DEFAULT_BLOCKED_PUBLISHERS),
            "recency_hours": DEFAULT_RECENCY_HOURS,
            "ai_relevance_enabled": True,
        }
    return {
        "include_keywords": list(row.include_keywords or []),
        "exclude_keywords": list(row.exclude_keywords or []),
        "blocked_publishers": list(row.blocked_publishers or []),
        "recency_hours": row.recency_hours or DEFAULT_RECENCY_HOURS,
        "ai_relevance_enabled": bool(row.ai_relevance_enabled),
    }


def is_blocked_publisher(url: str, blocked: list[str]) -> bool:
    """True if ``url``'s host contains any blocked-domain substring."""
    if not url or not blocked:
        return False
    low = url.lower()
    return any(d and d.strip().lower() in low for d in blocked)


def _keyword_hit(text: str, keywords: list[str]) -> bool:
    """True if any keyword appears in ``text`` as a word-bounded match."""
    if not text or not keywords:
        return False
    for kw in keywords:
        kw = (kw or "").strip()
        if kw and _term_pattern(kw).search(text):
            return True
    return False


def has_excluded_keyword(text: str, exclude_kws: list[str]) -> bool:
    """True if ``text`` contains an exclude keyword (→ drop the article)."""
    return _keyword_hit(text, exclude_kws)


def has_included_keyword(text: str, include_kws: list[str]) -> bool:
    """True if ``text`` contains an include keyword (→ keep the article)."""
    return _keyword_hit(text, include_kws)


def record_fetch_attempt(db: Session, feed_key: str, channel: str | None = None) -> None:
    """Stamp the most-recent-fetch time for ``feed_key``.

    Always advances ``feed_filter_configs.last_fetch_at`` — the UI's "Last fetch"
    stat — so it reflects worker activity (every cron tick), independent of
    whether any articles were ingested on that run.

    When ``channel`` is given ("google" | "publisher"), ALSO stamps the
    per-channel ``feed_fetch_state`` row that the tier-aware dispatcher reads to
    decide when that channel is next due. This MUST be per-channel: the two
    channels have different cadences (hot tier: publisher 20 min, google
    120 min), and a single shared stamp let the frequent publisher fetch keep
    resetting it below the google threshold, permanently starving google (which
    then never ran). See :func:`app.scheduling.select_due_indications`.
    """
    now = datetime.now(timezone.utc)
    row = db.get(FeedFilterConfig, feed_key)
    if row is None:
        row = FeedFilterConfig(feed_key=feed_key)
        db.add(row)
    row.last_fetch_at = now
    if channel:
        state = db.get(FeedFetchState, (feed_key, channel))
        if state is None:
            state = FeedFetchState(feed_key=feed_key, channel=channel)
            db.add(state)
        state.fetched_at = now
    db.commit()


def sanitize_published(published_at: datetime | None) -> datetime | None:
    """Drop obviously-bogus publication dates instead of storing them.

    Feeds occasionally claim absurd dates (unit-confused epoch timestamps that
    decode to year 4400/8800, or future-dated posts). A corrupt future date
    pins the article to the top of every recency-sorted feed forever, so
    anything more than 48 h in the future or before 2000 becomes None (the
    pipeline treats undated items as "never stale" and falls back to fetch
    time for display).
    """
    if published_at is None:
        return None
    if published_at.tzinfo is None:
        published_at = published_at.replace(tzinfo=timezone.utc)
    now = datetime.now(timezone.utc)
    if published_at > now + timedelta(hours=48) or published_at.year < 2000:
        return None
    return published_at


def is_stale(published_at: datetime | None, recency_hours: int) -> bool:
    """True if ``published_at`` is older than the recency window.

    A missing date is never stale (we keep undated items — the Google News
    ``when:Nd`` operator already filters server-side). A non-positive window
    disables the check.
    """
    if published_at is None or not recency_hours or recency_hours <= 0:
        return False
    if published_at.tzinfo is None:
        published_at = published_at.replace(tzinfo=timezone.utc)
    cutoff = datetime.now(timezone.utc) - timedelta(hours=recency_hours)
    return published_at < cutoff


def is_query_api_source(source_url: str | None) -> bool:
    """True for the query-API connectors (CT.gov / PubMed / SEC / openFDA).

    Their rows arrive already dated and already server-side filtered, so every
    recency gate exempts them. Imports are function-local: ``crawler`` imports
    ``app``, so a module-level import here would close the cycle.
    """
    if not source_url:
        return False
    from crawler.clinicaltrials import is_clinicaltrials_url
    from crawler.openfda import is_openfda_url
    from crawler.pubmed import is_pubmed_url
    from crawler.sec_edgar import is_sec_url
    return bool(
        is_clinicaltrials_url(source_url) or is_openfda_url(source_url)
        or is_sec_url(source_url) or is_pubmed_url(source_url)
    )


def source_recency_hours(
    scrapegraph_config: dict | None,
    url: str | None = None,
    publisher: str | None = None,
) -> int:
    """The recency window (hours) a listing source's articles are held to.

    Base is the source's own ``recency_hours``, falling back to
    ``settings.default_source_recency_hours`` (48h) when it pins none. A trusted
    KOL publisher widens it to ``settings.trusted_kol_recency_hours`` (~90d) —
    that analysis is evergreen and must not be purged by the news window.
    """
    from app.config import settings
    from app.materiality import is_trusted_kol_publisher
    hours = int(
        (scrapegraph_config or {}).get("recency_hours")
        or settings.default_source_recency_hours
    )
    if is_trusted_kol_publisher(url, publisher):
        hours = max(hours, int(settings.trusted_kol_recency_hours))
    return hours


def is_stale_for_source(
    published_at: datetime | None,
    scrapegraph_config: dict | None,
    url: str | None = None,
    publisher: str | None = None,
) -> bool:
    """The DATED half of the listing-source recency gate, in one place.

    ``fetch_full_text`` owns the full gate (it alone holds the fetched page, so
    it alone can resolve the *undated* case). But the dated case — a real
    ``published_at`` outside the window — is unambiguous from the DB row alone,
    so ``enrich_article`` re-checks it through this same helper. Both call sites
    therefore compute one identical verdict, and an article that ``fetch_full_text``
    dropped can never be re-admitted by a later enrich (2026-08-06: KRAS feeds
    filled with 2010-2025 press releases exactly that way).
    """
    if published_at is None:
        return False
    return is_stale(
        published_at, source_recency_hours(scrapegraph_config, url, publisher)
    )


def is_curated_source(crawl_batch_group: str | None) -> bool:
    """True for a source whose URL a human hand-picked in a client handover.

    A *discovered* source (a Google-News query, a PubMed search) yields undated
    rows when the row is junk — nav links, interstitials, listing furniture. A
    *curated* source yields undated rows for a mundane structural reason: an
    investor-relations events calendar and a newsroom index carry no per-item
    date at all. Dropping those two cases with one rule discards the second to
    protect against the first.

    Measured on the Remix pack (2026-08-11): 214 of its articles were undated,
    and every high-volume publisher among them was an IR events/presentations
    page — Biomea Fusion, Aptevo, Molecular Partners, Xencor, AbbVie, Actinium.
    That is the earnings-call and investor-day category the client's scope names
    explicitly, so the gate was discarding 100% of a requested category.
    """
    from app.config import settings
    if not crawl_batch_group:
        return False
    return crawl_batch_group in set(settings.curated_crawl_groups)


def log_filter_drop(
    db: Session,
    article_id,
    reason: str,
    *,
    stage=None,
    llm_response: dict | None = None,
    matched_keywords: list[str] | None = None,
    entities_found: dict | None = None,
) -> None:
    """Record WHY an article was filtered out, into ``article_filter_log``.

    Best-effort and non-committing, exactly like ``capture_corporate_catalyst``:
    the caller's own commit flushes this row alongside the article-status write,
    and an audit failure must never block or reverse a drop.

    ``stage`` stays NULL for the two ingest-time gates. ``FilterLogStage`` only
    models the three enrichment stages (a_keyword / b_ner / c_llm), and widening
    a Postgres enum needs a migration for no gain — ``reason`` already carries
    the precise cause and is what anyone actually queries.

    ``matched_keywords`` and ``entities_found`` fill two columns that have existed on
    ``article_filter_log`` since the initial schema and have never once been written. They
    turn a drop from an assertion into evidence: "dropped as irrelevant" is impossible to
    argue with, while "dropped as irrelevant, and here is the entity list the model
    extracted" is reviewable — and an empty entity list on a drop is the fingerprint of a
    fallback enrichment (a DeepSeek 402 rather than a real judgement), which is otherwise
    invisible at the point of the decision.
    """
    from app.models.enrichment import ArticleFilterLog, FilterResult
    try:
        db.add(ArticleFilterLog(
            article_id=article_id,
            stage=stage,
            result=FilterResult.failed,
            reason=reason,
            llm_response=llm_response,
            matched_keywords=matched_keywords,
            entities_found=entities_found,
        ))
    except Exception:  # noqa: BLE001 - an audit row must never block the drop
        logger.warning("filter-log write failed for %s (%s)", article_id, reason,
                       exc_info=True)

"""Transparent materiality scoring + content-type / source-tier derivation.

A senior CI function grades the world by *materiality*, not volume. This module
turns the fields we already extract (event_type, priority, source tier, whether
the asset is the article's subject) into a 0-100 score using **visible, tunable
rules** — no black-box model. The LLM only writes the prose "so-what" elsewhere;
the number you can defend in a briefing comes from here.

The same scale grades trial changes (Phase 3) so the feed and alerts speak one
materiality language.
"""
from __future__ import annotations

from urllib.parse import urlparse

# --- Event taxonomy → base materiality (0-100) ----------------------------
# How big a development of this KIND is, before source/priority/subject nudges.
EVENT_WEIGHT: dict[str, int] = {
    # Regulatory — the loudest
    "regulatory_approval": 95,
    "regulatory_action": 88,
    "safety_signal": 90,
    "safety_alert": 90,
    "label_change": 80,
    # Clinical
    "clinical_readout": 85,
    "trial_results": 82,
    "data_presentation": 62,
    # Corporate / deals
    "ma_licensing": 80,
    "partnership": 66,
    "financing": 55,
    "ipo": 58,
    # Pipeline / trial lifecycle
    "trial_status_change": 60,
    "trial_update": 55,
    "trial_initiation": 58,
    "trial_start": 58,
    "pipeline_update": 52,
    # Commercial
    "commercial_launch": 78,
    "pricing": 64,
    "guidance": 60,
    # CI Scientists Live — captured event types (04 §5). Earnings loudest;
    # medical_congress aligned with data_presentation.
    "earnings_call": 80,
    "investor_conference": 55,
    "medical_congress": 62,
    "kol_webinar": 45,
    # Corporate housekeeping / soft
    "personnel": 40,
    "conference": 38,
    "commentary": 30,
    "other": 35,
    # Non-CI administrative filings (equity grants, listing-rule notices, trading
    # plans) — near-zero competitive value; demoted hard so they don't reach the
    # leadership brief or the agent.
    "administrative": 5,
}
_DEFAULT_EVENT_WEIGHT = 45  # unknown/unset event types land mid-low

# Corporate-housekeeping filings that carry no competitive intelligence: Nasdaq
# inducement-grant notices, routine equity/RSU awards, 10b5-1 trading plans.
# Title-matched (high precision) so we can override an LLM that occasionally
# mislabels them as material pipeline updates. "inducement" is the comp/legal
# term (distinct from oncology "induction"), so it is safe to match.
_ADMIN_MARKERS = (
    "inducement", "rule 5635", "5635(", "10b5-1", "10b5–1",
    "equity award", "equity grant", "inducement grant", "rsu grant",
)


def is_administrative(title: str | None) -> bool:
    """True for non-CI corporate-housekeeping filings (equity grants, 10b5-1)."""
    t = (title or "").lower()
    return any(m in t for m in _ADMIN_MARKERS)

# Priority multiplier — the enrichment's own read of importance.
_PRIORITY_FACTOR = {"high": 1.0, "medium": 0.82, "low": 0.6, "ignore": 0.3}

# Source-tier nudge — primary sources are more material than aggregators.
_TIER_DELTA = {1: 6, 2: 0, 3: -10}

# Passing/exclusion-criteria-only mentions are a big materiality cut.
_MENTION_ONLY_DELTA = -45

# --- Source-tier classification -------------------------------------------
_TIER1_HOSTS = (
    "clinicaltrials.gov", "sec.gov", "fda.gov", "ema.europa.eu", "nih.gov",
    "accessdata.fda.gov", "nature.com", "nejm.org", "thelancet.com",
    "jamanetwork.com", "sciencedirect.com", " clinicaltrialsregister.eu",
)
# Aggregators / syndication / low-trust — tier 3.
_TIER3_HOSTS = (
    "news.google.com", "finance.yahoo.com", "msn.com", "biospace.com",
    "marketwatch.com", "seekingalpha.com", "benzinga.com", "stocktitan.net",
    "globenewswire.com", "prnewswire.com", "businesswire.com",
)


# Indication phrases that mark a trial as genuinely ABOUT a feed's topic. Used
# to set subject_match for CT.gov rows — the data-driven signal (not a hardcoded
# topical blocklist) that the view's exclude_mention_only toggle acts on.
INDICATION_TERMS: dict[str, tuple[str, ...]] = {
    "MASH": (
        "mash", "nash", "steatohepatitis", "masld", "nafld", "fatty liver",
        "hepatic steatosis", "liver fibrosis",
    ),
    "AUD": (
        "alcohol use disorder", "alcohol dependence", "alcohol abuse",
        "alcoholism", "alcohol consumption", "heavy drinking", "risky drinking",
        "alcohol craving", "alcohol withdrawal", "drinking behavior",
    ),
    "ALD": (
        "alcohol-associated liver", "alcohol associated liver",
        "alcoholic hepatitis", "alcoholic liver", "alcohol-related liver",
        "alcoholic cirrhosis", "alcohol-related cirrhosis",
    ),
}


def is_subject(db, feed_key: str, content_type: str, title: str | None, indications=None) -> bool:
    """True when the feed's topic is the article's SUBJECT.

    News (from topical keyword-rule queries) is always subject-true. A trial is
    subject-true only if an indication phrase for that feed appears in its TITLE —
    otherwise it is a passing/exclusion-criteria mention (e.g. semaglutide-for-PAD
    in MASH, or a myeloma trial that merely excludes "alcohol abuse" in AUD).

    P1-C5: the per-indication phrase list now comes from the registry
    (``indications.keyword_terms_for``, falling back to the seeded terms), so a
    newly-onboarded indication's trials are subject-detected with no code edit.

    NB: the LLM's ``indications`` field is deliberately ignored — enrichment runs
    feed-scoped, so it tags the feed_key onto essentially every row (a myeloid-
    cancer trial comes back as ``indications=[AUD]``), which makes it useless as
    a relevance signal. The trial's own title is the trustworthy signal.
    """
    if content_type != "trial_update":
        return True
    from app import indications as _ind
    t = (title or "").lower()
    return any(term in t for term in _ind.keyword_terms_for(db, (feed_key or "").upper()))


def content_indications(db, title: str | None, text: str | None = None) -> list[str]:
    """Content-derived indications — which ENABLED indications the article is actually
    ABOUT, by scanning its title+body against each one's registry keyword vocabulary
    (``indications.keyword_terms_for``, fallback-preserving) — the registry-driven
    replacement for the hardcoded ``INDICATION_TERMS`` scan (P1-C5).

    Unlike the feed-stamped ``indications`` column (which carries the feed_key onto
    every row), this reflects content: a T2D / obesity / oncology item surfaced by
    the MASH feed matches no tracked term and returns ``[]`` — so it no longer
    inflates the landscape, entity or analytics counts. A disabled indication is not
    scanned, so its content stops being tagged (the disable propagates here too).
    """
    from app import indications as _ind
    from app.query_builder import _term_hits
    # WORD-BOUNDED match (not raw substring): a bare acronym like "NASH" must not
    # fire inside "Nashville", nor "MASH" inside a surname — the exact false-positive
    # that cross-tagged a breast-cancer KOL interview onto the MASH feed. Reuses the
    # SAME matcher the keyword-RULE routing path uses (query_builder._term_hits:
    # case-insensitive word boundary + >=4-char guard) so the two content-routing
    # paths can no longer disagree. Off-topic -> [].
    hay = f"{title or ''} {text or ''}"
    return [
        k
        for k in _ind.get_enabled_keys(db)
        if _term_hits(hay, list(_ind.keyword_terms_for(db, k)))
    ]


def tag_indications(db, title: str | None, body: str | None = None,
                    llm_labels=None) -> list[str]:
    """The single content -> enabled-key tagging brain (P1-D4).

    Union of (a) a keyword scan of title+body against each enabled indication's
    registry ``keyword_terms`` (``content_indications``, P1-C5), (b) ontology
    resolution (label/synonym) of those hits PLUS any FREE-TEXT disease labels the
    LLM extracted (P1-D2, e.g. "fatty liver disease" -> MASH, "alcoholism" -> AUD),
    and (c) per-feed keyword-RULE ("string") matches (``app.keyword_rules.feeds_for_text``)
    so the same analyst strings that drive Google-News discovery also route scraped content;
    intersected with the enabled registry keys and deduped. Off-topic content -> [].

    This centralizes tagging so enrichment, dashboard, RAG and brief all resolve
    content the same way, and so the LLM emits free text (not a frozen enum) that a
    graph lookup turns into keys — onboarding an indication makes its content
    auto-tag with no code. The single-row enrich write to ``content_indications``
    stays direct (the mechanism-#2 carve-out); the bulk re-tag writes the staging
    column instead.
    """
    from app import indications as _ind
    enabled = set(_ind.get_enabled_keys(db))
    keys = list(content_indications(db, title, body))          # (a) keyword scan (already enabled-only)
    seed = [*keys, *(list(llm_labels) if llm_labels else [])]  # (b) resolve hits + LLM free-text labels
    if seed:
        try:
            from app import ontology
            for k in ontology.indication_keys_for(db, seed):
                if k in enabled:
                    keys.append(k)
        except Exception:  # noqa: BLE001 - ontology optional; never break tagging
            db.rollback()
    # (c) keyword-RULE (the analyst "strings") match — so the SAME strings that drive Google-News
    # discovery + RSS matching ALSO route scraped content: an article qualifying a feed's string is
    # ABOUT that feed. Unioned with (a)/(b); honours strict_topic_match. Flag-gated + best-effort.
    try:
        from app.config import settings
        if settings.strings_route_content:
            from app.keyword_rules import feeds_for_text
            for k in feeds_for_text(db, title, body):
                if k in enabled:
                    keys.append(k)
    except Exception:  # noqa: BLE001 - string routing optional; never break tagging
        db.rollback()
    return list(dict.fromkeys(keys))


def _host(url: str | None) -> str:
    try:
        return (urlparse(url or "").hostname or "").lower()
    except Exception:  # noqa: BLE001
        return ""


def is_trusted_kol_publisher(url: str | None, publisher: str | None = None) -> bool:
    """True for curated oncology KOL / expert-interview publishers
    (``settings.trusted_kol_publishers``). Their interview content ("Dr X on the FDA
    approval of ...") is editorially valuable but the generic relevance prompt is written
    to reject "podcasts / opinion pieces", so it would otherwise be hard-dropped. For a
    trusted publisher we skip the single-feed relevance drop and exempt the item from the
    aggressive news-recency purge (KOL analysis is evergreen). Visibility is still gated by
    content routing (``article_feeds.is_content``), so this never force-shows off-topic
    content. Matched on the URL host OR the publisher name (substring, case-insensitive)."""
    from app.config import settings
    hosts = [h.lower() for h in (settings.trusted_kol_publishers or []) if h]
    if not hosts:
        return False
    h = _host(url)
    pub = (publisher or "").lower()
    for t in hosts:
        # Match the full host in the URL, and the bare domain label (e.g. "onclive")
        # in the publisher name — FreshRSS/Google items carry a display publisher like
        # "OncLive articles" rather than the host.
        label = t.split(".", 1)[0]
        if t in h or t in pub or (len(label) >= 4 and label in pub):
            return True
    return False


def derive_content_type(url: str | None) -> str:
    """Classify a row by its source URL: news | trial_update | filing."""
    h = _host(url)
    if "clinicaltrials.gov" in h:
        return "trial_update"
    if "sec.gov" in h:
        return "filing"
    return "news"


def derive_source_tier(url: str | None, publisher: str | None = None) -> int:
    """1 primary · 2 trade press · 3 aggregator/syndication."""
    h = _host(url)
    if any(t.strip() in h for t in _TIER1_HOSTS if t.strip()):
        return 1
    if any(t in h for t in _TIER3_HOSTS):
        return 3
    # A company's own newsroom (PR) counts as primary even off the tier-1 list.
    pub = (publisher or "").lower()
    if any(w in pub for w in ("newsroom", "investor", "press release")):
        return 1
    return 2


def score(
    *,
    event_type: str | None,
    priority: str | None,
    source_tier: int | None = None,
    subject_match: bool | None = None,
) -> int:
    """Return a 0-100 materiality score from transparent rules.

    Composition: base(event_type) × priority_factor + tier_delta + mention_delta,
    clamped to [0, 100]. ``subject_match is False`` (a passing/exclusion-criteria
    mention) is the heaviest single cut — that is what demotes the off-topic
    CT.gov trials without a hardcoded topical blocklist.
    """
    base = EVENT_WEIGHT.get((event_type or "").lower(), _DEFAULT_EVENT_WEIGHT)
    factor = _PRIORITY_FACTOR.get((priority or "").lower(), 0.7)
    s = base * factor
    if source_tier in _TIER_DELTA:
        s += _TIER_DELTA[source_tier]
    if subject_match is False:
        s += _MENTION_ONLY_DELTA
    return max(0, min(100, round(s)))


def explain(
    *,
    event_type: str | None,
    priority: str | None,
    source_tier: int | None = None,
    subject_match: bool | None = None,
) -> dict:
    """Same as :func:`score` but returns the breakdown (for UI/debug)."""
    base = EVENT_WEIGHT.get((event_type or "").lower(), _DEFAULT_EVENT_WEIGHT)
    factor = _PRIORITY_FACTOR.get((priority or "").lower(), 0.7)
    return {
        "event_base": base,
        "priority_factor": factor,
        "tier_delta": _TIER_DELTA.get(source_tier or 2, 0),
        "mention_delta": _MENTION_ONLY_DELTA if subject_match is False else 0,
        "score": score(
            event_type=event_type, priority=priority,
            source_tier=source_tier, subject_match=subject_match,
        ),
    }

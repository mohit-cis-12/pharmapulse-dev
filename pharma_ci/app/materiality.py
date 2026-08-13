"""Content classification: indication tagging, content-type / source-tier derivation, and the
shared event vocabulary.

The module is named for a 0-100 "materiality" score it no longer computes. That score was
removed: it rendered next to the priority band as a second importance number, was derived partly
FROM that band (so the two were never independent evidence), and no reader could see how either
was reached. Importance is now one thing — the band the analyst set on the keyword row that
matched the article.

What remains is the classification work the rest of the pipeline depends on: ``tag_indications`` /
``content_indications`` (what the article is ABOUT, including the scope gate and the sibling
BROADCAST), ``is_subject``, the ``derive_*`` helpers, the title-quality and interstitial guards,
and ``EVENT_WEIGHT`` — kept as the shared event vocabulary and the source of the Coverage
console's event-type list, not as a weight table.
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


#: Below this many words the stored text is an RSS snippet, not the article body, and there is
#: simply not enough text to judge about-ness. Mirrors ``workers.crawl_tasks.MIN_FULL_TEXT_WORDS``
#: (duplicated rather than imported: ``app/`` must not import from ``workers/``).
_MIN_JUDGEABLE_WORDS = 90


def is_subject(db, feed_key: str, content_type: str, title: str | None, indications=None,
               *, body: str | None = None, word_count: int | None = None) -> bool:
    """True when the feed's topic is the article's SUBJECT (rather than a passing mention).

    A trial is subject-true only if an indication phrase for that feed appears in its TITLE —
    otherwise it is a passing/exclusion-criteria mention (e.g. semaglutide-for-PAD in MASH, or a
    myeloma trial that merely excludes "alcohol abuse" in AUD).

    NEWS used to return True unconditionally, on the reasoning that news arrives from topical
    keyword-rule queries and is therefore about the feed by construction. That stopped being true
    once ``content_indications`` began routing on a body-wide registry-vocabulary scan: a page whose
    global nav menu lists "Breast Cancer", or an article that name-drops the disease once in a
    market round-up, routes into the feed with no analyst rule involved. Because this function
    always said True for news, ``exclude_mention_only`` — which IS seeded on in the default views
    (``scripts/seed_feed_views.py``) and IS wired at ``app/api/feed.py`` — has never once filtered a
    news article. The filter existed, was switched on, and was a no-op.

    So under ``settings.subject_gate_news`` news is judged too. It is the article's subject when
    EITHER the feed's disease vocabulary appears in the TITLE (the same trustworthy title signal the
    trial branch uses and ``content_indications``' subject-gate uses), OR the article names a
    TRACKED ENTITY for this feed anywhere — an asset or trial acronym the analyst actually wrote
    into a keyword rule (``keyword_rules.topical_terms_for``). The second arm is what keeps
    "Pfizer's atirmociclib misses in FOURLIGHT-1" subject-true even when the headline never says
    "breast cancer".

    Two carve-outs, both load-bearing:

    * **Short body.** A blocked or failed full-text fetch leaves only the RSS snippet, which
      mechanically yields few term hits and often no title subject. Without this carve-out the gate
      would correlate with FETCH FAILURE rather than with relevance and would systematically bury
      every article whose extraction failed, whatever it was about.
    * **Flag-gated, default OFF.** This is the first thing in the pipeline that removes articles
      from a view, so it ships dark and is enabled only after the lane distribution has been
      measured on live traffic.

    NB: the LLM's ``indications`` field is deliberately ignored — enrichment runs feed-scoped, so it
    tags the feed_key onto essentially every row (a myeloid-cancer trial comes back as
    ``indications=[AUD]``), which makes it useless as a relevance signal.
    """
    from app import indications as _ind
    from app.query_builder import _term_pattern
    fk = (feed_key or "").upper()
    ttl = (title or "").lower()

    if content_type == "trial_update":
        return any(term in ttl for term in _ind.keyword_terms_for(db, fk))

    from app.config import settings
    if not settings.subject_gate_news:
        return True                      # legacy behaviour: news is always its own subject
    # Too little text to judge — never let an extraction failure read as "off topic".
    if word_count is not None and word_count < _MIN_JUDGEABLE_WORDS:
        return True

    # (a) the disease itself is in the title -> unambiguously the subject.
    if any(_term_pattern(t).search(ttl) for t in _ind.keyword_terms_for(db, fk) if t and len(t) >= 4):
        return True
    # (b) it names something the analyst TRACKS (asset / trial acronym) anywhere in the article.
    #     Scoped to this feed's own rules, so a BC asset cannot make an article subject-true in MASH.
    from app.keyword_rules import topical_terms_for
    hay = f"{title or ''} {body or ''}"
    return any(_term_pattern(t).search(hay) for t in topical_terms_for(db, fk))


# A non-subject indication (its name NOT in the title) whose ONLY evidence is this
# many distinct generic terms or fewer is treated as an INCIDENTAL mention, not
# about-ness — dropped when the article clearly has a different subject. Two lets
# a lone nav-menu category ("Breast Cancer") plus one co-occurring generic setting
# term ("post-menopausal") still be pruned, while a genuinely co-covered indication
# (many distinct terms, or named in the title) survives.
_INCIDENTAL_MAX_DISTINCT_TERMS = 2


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

    SUBJECT-GATE (boilerplate cross-feed leak fix): scraped pages carry the site's
    global nav — a health-news menu that lists "Breast Cancer" alongside every other
    therapy area — inside ``cleaned_text``. A pure keyword scan then reads that lone
    nav mention as about-ness and cross-tags, e.g., a MASH article onto the BC feed
    (a MASH-subject page whose footer nav says "Breast Cancer"). So once the article
    HAS a subject indication — one whose phrase appears in the TITLE, the same
    trustworthy signal :func:`is_subject` uses — any OTHER indication that is merely
    incidental (not in the title AND matched by only ``_INCIDENTAL_MAX_DISTINCT_TERMS``
    distinct generic terms) is dropped. This never touches single-topic articles or
    articles with no title-level subject (nothing to be dominated by → unchanged), and
    a genuine dual-SUBJECT (both named in the title, or richly co-covered) is kept.
    """
    from app import indications as _ind
    from app.query_builder import _term_pattern
    # WORD-BOUNDED match (not raw substring): a bare acronym like "NASH" must not
    # fire inside "Nashville", nor "MASH" inside a surname — the exact false-positive
    # that cross-tagged a breast-cancer KOL interview onto the MASH feed. Reuses the
    # SAME matcher the keyword-RULE routing path uses (query_builder._term_pattern:
    # case-insensitive word boundary + >=4-char guard) so the two content-routing
    # paths can no longer disagree. Off-topic -> [].
    hay = f"{title or ''} {text or ''}"
    ttl = title or ""
    # Per hit indication: (is_subject, distinct_term_count). Only >=4-char terms match
    # (the same guard _term_hits applies), so short/ambiguous tokens never contribute.
    hits: dict[str, tuple[bool, int]] = {}
    for k in _ind.get_enabled_keys(db):
        terms = [t for t in _ind.keyword_terms_for(db, k) if t and len(t) >= 4]
        matched = [t for t in terms if _term_pattern(t).search(hay)]
        if not matched:
            continue
        subject = any(_term_pattern(t).search(ttl) for t in matched)
        hits[k] = (subject, len({m.lower() for m in matched}))
    has_subject = any(sub for sub, _ in hits.values())
    keys = [
        k
        for k, (subject, distinct) in hits.items()
        # Drop only a NON-subject, weakly-present indication when SOME OTHER indication
        # is the title subject; everything else (incl. the whole single-topic case) stays.
        if subject
        or not has_subject
        or distinct > _INCIDENTAL_MAX_DISTINCT_TERMS
    ]
    # Per-feed content SCOPE (BC_HRP = HR+/HER2- only): applied at the base derivation
    # so EVERY path that recomputes membership — enrich, the §B re-tag PROPOSE, any
    # bulk reclassify — is scoped identically and cannot re-introduce an out-of-scope
    # item. No-op for feeds with no scope gate. Uses title + body (no LLM
    # products/molecules here; the in-scope rescue reads the body).
    # Sibling BROADCAST (parent/child families, e.g. KRAS -> KRAS_PDAC/NSCLC/CRC):
    # family-wide news naming no tumour at all (a financing round, a licensing deal)
    # matches only the parent, because no child's independent scan can tell "no tumour
    # named" from "another tumour named". Runs AFTER the scope gate so it can never
    # re-add a key the gate just rejected. No-op outside a registered family.
    from app.feed_broadcast import apply_broadcast
    from app.feed_scope import apply_scope_gates
    return apply_broadcast(apply_scope_gates(keys, title, body=text), title, body=text)


def tag_indications(db, title: str | None, body: str | None = None,
                    llm_labels=None, rule_matches: dict | None = None) -> list[str]:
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
            # `rule_matches` lets a caller that ALREADY ran the keyword matcher hand the result
            # in rather than paying for it twice. Matching one article costs a regex pass over
            # every rule of every feed (1,341 rules on staging, ~140ms/article measured), and
            # the enrich worker needs the same match a second time to read the band off the
            # matched row — so without this the most expensive routing step runs twice per
            # article for no gain.
            if rule_matches is None:
                from app.keyword_rules import feeds_for_text
                matched_keys = feeds_for_text(db, title, body)
            else:
                matched_keys = list(rule_matches)
            for k in matched_keys:
                if k in enabled:
                    keys.append(k)
    except Exception:  # noqa: BLE001 - string routing optional; never break tagging
        db.rollback()
    # Re-apply the per-feed content SCOPE after the ontology + keyword-rule unions:
    # those can re-add a feed key (e.g. a BC keyword rule) that the scope gate already
    # rejected, so the LAST word must be the scope gate. No-op for ungated feeds.
    # …then the sibling BROADCAST, again last: the ontology/keyword-rule unions above can
    # add the parent key on their own, and that parent hit deserves the same family
    # treatment as one derived from the keyword scan.
    from app.feed_broadcast import apply_broadcast
    from app.feed_scope import apply_scope_gates
    scoped = apply_scope_gates(list(dict.fromkeys(keys)), title, body=body)
    return apply_broadcast(scoped, title, body=body)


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


def is_trusted_regulatory_source(url: str | None, publisher: str | None = None) -> bool:
    """True for official regulator / agency domains (``settings.trusted_regulatory_domains`` —
    FDA / EMA / MHRA / PMDA / …). An agency document (approval letter, PRAC / CHMP agenda,
    safety communication) is authoritative even when, taken as a whole, it is not "genuinely
    about" one indication — a PRAC agenda lists dozens of drugs across every therapy area — so
    the generic single-feed relevance prompt would hard-drop it. Like ``is_trusted_kol_publisher``
    we skip that single-feed relevance drop; visibility stays gated by content routing
    (``article_feeds.is_content``), so an agency doc only surfaces in a feed whose drug / topic
    its own text actually names. Matched on the URL host OR the publisher name (substring,
    case-insensitive)."""
    from app.config import settings
    domains = [d.lower() for d in (settings.trusted_regulatory_domains or []) if d]
    if not domains:
        return False
    h = _host(url)
    pub = (publisher or "").lower()
    return any(d in h or d in pub for d in domains)


# Nav / boilerplate "titles" that scrapy listing scrapers emit as pseudo-articles — language
# switchers (EMA / EC multilingual nav) and menu labels. Their scraped body often dumps the whole
# page, so content routing would wrongly tag them; drop them before that can happen. Exact-match
# (lowercased, whitespace-collapsed) so it can never clip a real headline.
_BOILERPLATE_TITLES = frozenset({
    "english", "português", "polski", "dansk", "deutsch", "nederlands", "malti", "español",
    "français", "čeština", "български", "italiano", "magyar", "română", "slovenčina",
    "slovenščina", "suomi", "svenska", "eesti", "latviešu", "lietuvių", "ελληνικά", "hrvatski",
    "gaeilge",
    "see all news", "read more", "load more", "show more", "view all", "see all", "see more",
    "back to top", "next", "previous", "home", "news", "events", "search", "menu",
    "skip to main content", "cookies", "accept all cookies", "subscribe", "sign in", "log in",
    # section / index labels a listing scraper grabs as a pseudo-headline
    "pdf", "press releases", "press release", "source info", "what's new", "whats new",
    "media", "media center", "media centre", "overview", "all news", "latest news",
    "新闻速递", "新闻中心", "公司新闻", "恒瑞医药",
})


def is_low_quality_title(title: str | None) -> bool:
    """True for a scrapy nav / boilerplate / extraction-artifact pseudo-title.

    Combines an exact-match blocklist (language switchers, menu/section labels) with a
    tight heuristic for extraction fragments — a pure number ("2"), a ≤3-char token
    ("PDF", "b"), or an all-punctuation string — none of which is ever a real headline.
    An empty title is NOT treated as junk (title extraction can transiently fail on a
    real article)."""
    t = " ".join((title or "").split()).strip()
    if not t:
        return False
    tl = t.lower()
    if tl in _BOILERPLATE_TITLES:
        return True
    # Extraction fragments: pure digits, or a single short token with no headline shape.
    if t.isdigit():
        return True
    if " " not in t and len(t) <= 3:
        return True
    if not any(c.isalnum() for c in t):
        return True
    return False


# Bot-block / error-page interstitial titles a full-text fetch lands on when a
# publisher (notably Cloudflare-fronted pubmed.ncbi.nlm.nih.gov) blocks the
# scraper. These must NEVER overwrite the good listing/API title: they are the
# page's own <title>, not the article's. Distinctive MULTI-WORD phrases only, so
# a real headline ("Medication Error in ...") is never clipped.
_INTERSTITIAL_TITLE_MARKERS = (
    "checking your browser", "just a moment", "attention required",
    "access denied", "are you a robot", "verifying you are human",
    "verify you are human", "human verification", "security check",
    "enable javascript", "please wait", "one moment", "captcha", "cloudflare",
    "site maintenance", "temporarily unavailable", "service unavailable",
    "403 forbidden", "404 not found", "page not found", "not acceptable",
    "request blocked", "bot detection", "request could not be satisfied",
)


def is_interstitial_title(title: str | None) -> bool:
    """True for a bot-block / error interstitial page title (Cloudflare "Checking
    your browser", "Just a moment", "Access denied", "Page not found", …).

    A full-text fetch that hits such a page must not replace the article's real
    title (or body) with the interstitial. Substring match on distinctive
    multi-word phrases (case-insensitive) so a genuine headline is never dropped."""
    t = " ".join((title or "").split()).lower()
    return bool(t) and any(m in t for m in _INTERSTITIAL_TITLE_MARKERS)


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


# --- Feed content-category classification (reader-facing filter buckets) -----
# Every article lands in exactly ONE leaf bucket. The feed's category filter
# groups these leaves into the reader-facing two-tier taxonomy:
#   Press & PR   -> news | company_pr | newswire
#   Regulatory   -> regulatory | filing
#   Science      -> pubmed | clinical_trial
#   Conferences  -> conference
# Classification reuses signals we already derive (content_type, event_type, URL
# host, publisher, optional source_type) with a FIXED precedence — most-specific
# signal first — so the bucket is deterministic. Anything we cannot place
# confidently falls back to 'news' (the safe default): a category filter then
# only ever hides buckets the reader explicitly deselected, and never silently
# drops an unclassifiable item. The filter is additive intelligence, not a new
# way to lose news.
FEED_CATEGORY_VALUES: tuple[str, ...] = (
    "news", "company_pr", "newswire",
    "regulatory", "filing",
    "pubmed", "clinical_trial",
    "conference",
)

# Registries / trial hosts -> Clinical Trials.
_CATEGORY_CT_HOSTS = (
    "clinicaltrials.gov", "clinicaltrialsregister.eu", "euclinicaltrials.eu",
)
# PubMed + peer-reviewed literature / preprint hosts -> Science:PubMed.
_CATEGORY_PUBMED_HOSTS = (
    "pubmed.ncbi.nlm.nih.gov", "ncbi.nlm.nih.gov", "nature.com", "nejm.org",
    "thelancet.com", "jamanetwork.com", "sciencedirect.com", "journals.plos.org",
    "ahajournals.org", "biorxiv.org", "medrxiv.org", "annalsofoncology.org",
)
# Official regulator / agency hosts -> Regulatory:FDA/EMA (mirrors the trusted
# regulator set in app.filtering.DEFAULT_ALLOWED_PUBLISHERS).
_CATEGORY_REGULATOR_HOSTS = (
    "fda.gov", "accessdata.fda.gov", "ema.europa.eu", "mhra.gov.uk", "pmda.go.jp",
    "hc-sc.gc.ca", "canada.ca", "tga.gov.au", "swissmedic.ch", "nmpa.gov.cn",
    "cdsco.gov.in", "who.int", "ec.europa.eu",
)
# PR distributors — companies issue here first -> Press & PR:Newswire.
_CATEGORY_NEWSWIRE_HOSTS = (
    "prnewswire.com", "prnewswire.co.uk", "globenewswire.com", "businesswire.com",
    "accesswire.com", "newsfilecorp.com", "prweb.com", "einnews.com",
    "einpresswire.com", "newswire.com",
)
# Live/scheduled event event_types -> Conferences.
_CATEGORY_CONFERENCE_EVENTS = (
    "medical_congress", "investor_conference", "kol_webinar", "conference",
)
# Company IR / newsroom signals (for sources with no source_type row) -> Company PR.
# NB: deliberately NOT "news" — that prefix is ambiguous (news.google.com,
# news.bloomberg.com are trade press, not company IR). Company newsrooms whose
# host gives no IR signal are caught by source_type ('company'/'investor').
_CATEGORY_IR_SUBDOMAINS = ("ir", "investor", "investors", "newsroom")
_CATEGORY_IR_PUB_MARKERS = (
    "newsroom", "press release", "media centre", "media center", "media-centre",
)


def _host_in(host: str, domains) -> bool:
    """True if ``host`` equals, or is a sub-domain of, any domain in ``domains``.

    Label-boundary (right-anchored) match — NOT a bare substring: 'newswire.com'
    matches 'www.newswire.com' but NOT 'bionewswire.com'; 'nature.com' matches
    'www.nature.com' but NOT 'signature.com'; and 'clinicaltrials.gov' does not
    match a spoofed 'clinicaltrials.gov.evil.com'. This is what keeps a genuine
    trade-press item off a distributor/registry bucket it could be hidden under.
    """
    return any(host == d or host.endswith("." + d) for d in domains)


def derive_feed_category(
    url: str | None,
    publisher: str | None = None,
    content_type: str | None = None,
    event_type: str | None = None,
    source_type: str | None = None,
) -> str:
    """Classify an article into one reader-facing feed-category leaf bucket.

    Returns one of :data:`FEED_CATEGORY_VALUES`. Fixed precedence (first match
    wins); unclassifiable -> 'news' so a category filter never silently hides an
    item it could not place. ``content_type``/``event_type`` come from the
    enrichment, ``source_type`` from the Source row when one exists (None for
    Google-News-sourced articles — the host/publisher heuristics carry those)."""
    h = _host(url)
    ct = (content_type or "").lower()
    et = (event_type or "").lower()
    st = (source_type or "").lower()
    pub = (publisher or "").lower()

    # Manual CI-Scientists-Live captures (earnings/congress/KOL) — explicit signal.
    if ct == "event_capture":
        return "conference"
    # CT.gov trial updates (content_type set by derive_content_type, or host).
    if ct == "trial_update" or _host_in(h, _CATEGORY_CT_HOSTS):
        return "clinical_trial"
    # SEC filings.
    if ct == "filing" or _host_in(h, ("sec.gov",)):
        return "filing"
    # Peer-reviewed literature / PubMed.
    if _host_in(h, _CATEGORY_PUBMED_HOSTS):
        return "pubmed"
    # Official regulators.
    if st == "regulator" or _host_in(h, _CATEGORY_REGULATOR_HOSTS):
        return "regulatory"
    # A 'clinical' source that is not CT.gov and not a known literature host is
    # still registry/literature-class — treat as the Science:PubMed bucket.
    if st == "clinical":
        return "pubmed"
    # Congress / investor-day / KOL-webinar event types (non-captured).
    if et in _CATEGORY_CONFERENCE_EVENTS:
        return "conference"
    # PR-distributor newswires.
    if _host_in(h, _CATEGORY_NEWSWIRE_HOSTS):
        return "newswire"
    # Company's own PR / investor-relations page.
    if st in ("company", "investor"):
        return "company_pr"
    # IR / newsroom sub-domain anywhere in the host (www.ir.pfizer.com — check
    # every label, not just the first), or a company-PR marker in the publisher.
    if set(h.split(".")) & set(_CATEGORY_IR_SUBDOMAINS) or any(m in pub for m in _CATEGORY_IR_PUB_MARKERS):
        return "company_pr"
    # Trade press and everything else -> the safe default bucket.
    return "news"


# REMOVED: score() and explain().
#
# The 0-100 article materiality score is gone. It sat next to the priority band on every card as
# a second, competing importance number, computed from four inputs the reader could not see —
# one of which was the band itself, so the two were never independent evidence.
#
# EVENT_WEIGHT above is deliberately kept. It no longer feeds a score, but it is the only source
# of the Coverage console's event-type option list (app/api/feed_views.py), and its keys are the
# event vocabulary the enrichment prompt and the alert lane share.
#
# The trial-change score (trial_changes.materiality, app/trial_diff.py) is a DIFFERENT column
# with its own per-field weight table and is untouched.

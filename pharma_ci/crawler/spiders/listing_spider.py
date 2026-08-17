"""Multi-step listing crawl — the engine behind the ~1000-URL monitor.

For every :class:`Source` whose ``scraping_method`` is ``scrapy`` / ``playwright``
/ ``scrapegraph`` (i.e. a company news / press-release *listing page* rather than
an RSS feed), :func:`run_listing_crawl`:

1. **Stealth-fetches** the listing page via :func:`crawler.stealth_fetcher.stealth_fetch`
   — a spoofed Chrome fingerprint (and a real JS browser when needed) so the page
   load isn't bot-flagged.
2. **Extracts** candidate ``{url, title, published}`` items with a HYBRID strategy
   (cheapest that works wins):
     * configured CSS selectors  (``source.scrapegraph_config``), else
     * a generic anchor heuristic, else
     * **Scrapegraph-ai** LLM extraction (zero-config fallback for any layout).
3. Keeps only items inside the **recency window** (default 3 days) and applies the
   user's per-feed **noise filters** — blocked publishers, trusted-source
   allowlist, exclude keywords, and optional required (include) keywords — reusing
   the exact same :mod:`app.filtering` helpers as the RSS path.
4. Persists new ``RawDocument`` + ``Article`` rows and returns their ids. The
   caller (:func:`workers.crawl_tasks.crawl_source`) chains ``fetch_full_text`` →
   ``enrich_article`` for each, exactly as the RSS path does.
"""
from __future__ import annotations

import logging
import re
from datetime import datetime, timedelta, timezone
from urllib.parse import urljoin, urlparse

from bs4 import BeautifulSoup

from sqlalchemy import select

from app.database import SessionLocal
from app.filtering import (
    has_excluded_keyword,
    has_included_keyword,
    is_allowed_publisher,
    is_blocked_publisher,
    is_stale,
    load_allowlist,
    load_filter_config,
)
from app.outlet import resolve_publisher
from app.models.article import Article, ArticleStatus
from app.models.document import ExtractionMethod, ExtractionStatus, RawDocument
from crawler.clinicaltrials import fetch_recent_trials, is_clinicaltrials_url
from crawler.openfda import fetch_openfda, is_openfda_url
from crawler.pubmed import fetch_pubmed, is_pubmed_url
from crawler.sec_edgar import fetch_sec_edgar, is_sec_url
from crawler.spiders.base_spider import content_hash, url_hash
from crawler.stealth_fetcher import stealth_fetch

logger = logging.getLogger(__name__)

#: Matches `RawDocument.url` (VARCHAR(2048)). Enforced HERE, at the point of capture,
#: because the alternative is a DataError that aborts the entire crawl run.
_MAX_URL_CHARS = 2048

# Default look-back window for the listing monitor: "today's news only" (24h).
# A source can widen this via scrapegraph_config["recency_hours"] (e.g. CT.gov /
# PubMed query sources use 168). Enforced at the listing gate AND, after the
# article page is fetched, on the VERIFIED publish date (workers/crawl_tasks.py).
DEFAULT_RECENCY_HOURS = 24
# Never queue more than this many links from one listing page per run — a guard
# against a layout that makes every nav link look like an article.
MAX_CANDIDATES = 40
# Known feed keys the News UI is organised around. A source's therapy area maps
# to one of these so its articles land in the right feed.
KNOWN_FEEDS = ("MASH", "AUD", "ALD")

# Anchor text shorter than this is almost never a real headline (nav, "more",
# social icons). Used by the generic heuristic.
_MIN_HEADLINE_CHARS = 30
# href path fragments that strongly suggest an article rather than a nav link.
_ARTICLE_PATH_HINTS = (
    "/news", "/press", "/media", "/article", "/story", "/announcement",
    "/release", "/newsroom", "/press-release", "/insights", "/blog", "/post",
)
# Path / link-text fragments that are navigation or boilerplate, never articles.
# Checked against both the URL path and the link text so "Contact us",
# "Code of conduct", cookie/privacy/careers links don't pollute the feed.
_BOILERPLATE = (
    "contact", "privacy", "cookie", "/terms", "code-of-conduct", "our-purpose",
    "community-guidelines", "disclaimer", "/legal", "career", "/about",
    "about-us", "sitemap", "accessibility", "/login", "sign-in", "signin",
    "subscribe", "newsletter", "modern-slavery", "data-privacy", "social-media",
    "/search", "/esg", "sustainability", "investors-overview", "/partnering",
    "/people", "email-alerts", "/rss", "/products", "/jobs",
)
# A YYYY date segment in the path is a strong "this is a dated article" signal.
_YEAR_IN_PATH = re.compile(r"/20[12]\d[/-]")
# href patterns that are never articles.
_SKIP_HREF = re.compile(r"^(#|mailto:|tel:|javascript:)", re.I)
# Date formats seen in listing rows, tried in order after ISO.
_DATE_FORMATS = (
    "%b %d, %Y", "%B %d, %Y", "%d %B %Y", "%d %b %Y",
    "%Y/%m/%d", "%m/%d/%Y", "%d-%m-%Y", "%d.%m.%Y",
)
_ISO_DATE_RE = re.compile(r"\b(\d{4}-\d{2}-\d{2})(?:[T ]\d{2}:\d{2})?")
_TEXT_DATE_RE = re.compile(
    r"\b(\d{1,2}\s+[A-Za-z]{3,9}\s+\d{4}"
    r"|[A-Za-z]{3,9}\s+\d{1,2},?\s+\d{4}"
    r"|\d{4}/\d{2}/\d{2}|\d{1,2}/\d{1,2}/\d{4})\b"
)


def _feed_key_for_source(source, cfg: dict) -> str | None:
    """Resolve which News-UI feed (MASH/AUD/ALD) a source's articles belong to.

    LEGACY fallback (P2-A4): the single-valued derivation from ``scrapegraph_config['feed_key']``
    / ``therapy_areas``. ``_feed_keys_for_source`` (the authoritative ``source_feeds`` read)
    prefers this only when a source has no ``source_feeds`` rows yet."""
    explicit = (cfg.get("feed_key") or "").upper()
    if explicit in KNOWN_FEEDS:
        return explicit
    for area in source.therapy_areas or []:
        up = (area or "").upper()
        if up in KNOWN_FEEDS:
            return up
    return None


def _feed_keys_for_source(db, source, cfg: dict | None = None) -> list[str]:
    """The indication feeds a source supplies (P2-A4) — read from the AUTHORITATIVE
    ``source_feeds`` plane (enabled rows only), sorted by key. Falls back to the legacy
    single-value derivation (``_feed_key_for_source``) when the source has no ``source_feeds``
    rows yet, so an un-migrated source never goes dark. Behavior-preserving today: the A3
    backfill seeded ``source_feeds`` 1:1 from the same bindings, so ``[0]`` == the legacy key."""
    from app.models.source_feed import SourceFeed
    rows = db.execute(
        select(SourceFeed.feed_key)
        .where(SourceFeed.source_id == source.id, SourceFeed.enabled.is_(True))
        .distinct()
    ).scalars().all()
    keys = sorted(k for k in rows if k)
    if keys:
        return keys
    legacy = _feed_key_for_source(source, cfg if cfg is not None else (source.scrapegraph_config or {}))
    return [legacy] if legacy else []


def _plausible_pub_date(dt: datetime | None) -> datetime | None:
    """Reject an implausible publish date — a parser artifact, not a real date.

    A news/listing article is published in the PAST, in the modern era. Two things
    masquerade as dates and float junk to the TOP of the feed (it sorts on this
    key): an identifier that scans as ``M/D/Y`` (EMA orphan-designation numbers
    ``EU/3/26/3239`` parse to year 3239), and a FUTURE date lifted from the page
    body (a PDUFA/target date), which a real publish date can never be. Both are
    dropped to None so the item sinks (NULLS LAST) instead of ranking as freshest.
    A small forward skew is allowed for timezone slop."""
    if dt is None:
        return None
    now = datetime.now(timezone.utc)
    if dt.year < 2000 or dt > now + timedelta(days=2):
        return None
    return dt


def _parse_date(text: str | None) -> datetime | None:
    """Best-effort tz-aware date from a listing string (ISO, then common formats)."""
    if not text:
        return None
    text = text.strip()
    iso = _ISO_DATE_RE.search(text)
    if iso:
        try:
            return _plausible_pub_date(
                datetime.fromisoformat(iso.group(1)).replace(tzinfo=timezone.utc))
        except ValueError:
            pass
    m = _TEXT_DATE_RE.search(text)
    candidate = m.group(1) if m else text[:32]
    for fmt in _DATE_FORMATS:
        try:
            return _plausible_pub_date(
                datetime.strptime(candidate, fmt).replace(tzinfo=timezone.utc))
        except ValueError:
            continue
    return None


def _looks_like_article(href: str, text: str) -> bool:
    """Heuristic: is this anchor a news article rather than nav/boilerplate?"""
    if not href or _SKIP_HREF.match(href):
        return False
    path = urlparse(href).path.lower()
    if not path or path == "/":
        return False
    low_text = (text or "").strip().lower()
    # Drop navigation / legal / boilerplate links outright.
    if any(b in path or b in low_text for b in _BOILERPLATE):
        return False
    has_hint = any(hint in path for hint in _ARTICLE_PATH_HINTS)
    has_year = bool(_YEAR_IN_PATH.search(path))
    # A long, slug-style path with a headline-length link text is usually an
    # article even without an obvious /news/ prefix or date.
    long_slug = len(text.strip()) >= _MIN_HEADLINE_CHARS and path.count("-") >= 2
    return has_hint or has_year or long_slug


# Non-article downloads/boilerplate that IR / results pages list (PDFs, decks,
# transcripts, results appendices). These are date-poor and not news; dropping
# them up front avoids fetching-then-discarding the bulk of the undated junk.
_NON_ARTICLE_EXT = re.compile(r"\.(pdf|pptx?|xlsx?|docx?|zip)(\?|$)", re.I)
_NON_ARTICLE_TEXT = (
    "(pdf", "pdf -", "download the presentation", "download pdf",
    "results appendix", "clinical trials appendix", "earnings call transcript",
    "conference presentation", "webcast", "conference call replay",
    "meet the management", "fact sheet",
)


def _is_non_article(href: str, text: str) -> bool:
    """True for a non-news download/deck/transcript link (applies to every
    extraction path: CSS, heuristic and LLM candidates)."""
    path = urlparse(href or "").path.lower()
    if _NON_ARTICLE_EXT.search(path):
        return True
    hay = f"{path} {(text or '').lower()}"
    return any(s in hay for s in _NON_ARTICLE_TEXT)


def _nearby_date(tag) -> datetime | None:
    """Look for a <time> tag or date-like text near an anchor."""
    for anc in (tag, tag.parent, getattr(tag.parent, "parent", None)):
        if anc is None:
            continue
        t = anc.find("time") if hasattr(anc, "find") else None
        if t is not None:
            dt = _parse_date(t.get("datetime") or t.get_text(" ", strip=True))
            if dt:
                return dt
        dt = _parse_date(anc.get_text(" ", strip=True))
        if dt:
            return dt
    return None


def _extract_css(soup: BeautifulSoup, base_url: str, cfg: dict) -> list[dict]:
    """Extract candidates using per-source CSS selectors (most precise)."""
    item_sel = cfg.get("item_selector")
    if not item_sel:
        return []
    link_sel = cfg.get("link_selector", "a")
    date_sel = cfg.get("date_selector")
    out: list[dict] = []
    for row in soup.select(item_sel):
        a = row.select_one(link_sel) if link_sel else row.find("a")
        if not a or not a.get("href"):
            continue
        title = a.get_text(" ", strip=True)
        date_text = None
        if date_sel:
            d = row.select_one(date_sel)
            date_text = d.get_text(" ", strip=True) if d else None
        out.append(
            {
                "url": urljoin(base_url, a["href"]),
                "title": title,
                "published": _parse_date(date_text) or _nearby_date(a),
            }
        )
    return out


def _extract_heuristic(soup: BeautifulSoup, base_url: str) -> list[dict]:
    """Zero-config extraction: every anchor that looks like a news article."""
    seen: set[str] = set()
    out: list[dict] = []
    for a in soup.find_all("a", href=True):
        href = a["href"].strip()
        text = a.get_text(" ", strip=True)
        if not _looks_like_article(href, text):
            continue
        absolute = urljoin(base_url, href)
        key = absolute.split("#", 1)[0]
        if key in seen:
            continue
        seen.add(key)
        out.append(
            {"url": absolute, "title": text or absolute, "published": _nearby_date(a)}
        )
    return out


def _extract_llm(source, html: str, base_url: str) -> list[dict]:
    """LLM fallback — Scrapegraph-ai reads the already-fetched HTML (no refetch).

    Passing the captured HTML as the source means Scrapegraph parses our
    stealth-fetched page instead of fetching the URL itself (which would risk a
    fresh bot-block). Returns ``[]`` on any failure so the run degrades to
    whatever the cheaper extractors found.
    """
    try:
        from scrapegraphai.graphs import SmartScraperGraph
    except ImportError:
        logger.warning("scrapegraphai not installed — LLM extraction unavailable")
        return []

    config = _scrapegraph_config(source)
    prompt = (
        "From this news/press-release listing page, extract the most recent "
        "article links. Return a JSON object with a single key 'articles' whose "
        "value is a list of objects, each with keys 'title', 'url', and 'date' "
        "(the publication date as shown, or null)."
    )
    try:
        graph = SmartScraperGraph(prompt=prompt, source=html, config=config)
        result = graph.run() or {}
    except Exception as exc:  # noqa: BLE001
        logger.warning("scrapegraph LLM extraction failed for %s: %s", base_url, exc)
        return []

    out: list[dict] = []
    for item in result.get("articles", []) or []:
        url = (item.get("url") or "").strip()
        if not url:
            continue
        out.append(
            {
                "url": urljoin(base_url, url),
                "title": (item.get("title") or url).strip(),
                "published": _parse_date(item.get("date")),
            }
        )
    return out


def _scrapegraph_config(source) -> dict:
    """Build the Scrapegraph-ai LLM config for the listing-page LLM extractor.

    Resolution order: a per-source override in ``scrapegraph_config``
    (provider / model / endpoint / api_key) wins; otherwise the global **scrape**
    AI profile — set live from the AI Settings page — is used. Switch the model
    there between OpenAI, a local Ollama model (e.g. ``gemma3:4b``), Anthropic,
    Gemini, DeepSeek, or **any OpenAI-compatible** provider (Kimi/Moonshot, Groq,
    OpenRouter, a local vLLM) by choosing ``openai`` and giving its base URL as
    the endpoint.
    """
    from app.config import settings
    from app.crypto import decrypt_config
    from app.llm import PROFILE_SCRAPE, resolve_profile

    # Decrypt at the point of USE, mirroring llm.resolve_profile: `scrapegraph_config`
    # is stored with its credentials Fernet-encrypted, so reading `api_key` raw here
    # would hand ciphertext to the provider as a bearer token (a 401 with no obvious
    # cause). decrypt_config passes legacy plaintext through unchanged, so a source
    # written before encryption shipped keeps working.
    src = decrypt_config(source.scrapegraph_config) or {}
    prof = resolve_profile(PROFILE_SCRAPE)
    provider = (src.get("provider") or prof["provider"] or "openai").lower()
    model = src.get("model") or prof["model"]
    endpoint = src.get("base_url") or src.get("endpoint") or prof.get("endpoint") or ""
    api_key = src.get("api_key") or prof.get("api_key") or ""

    if provider == "ollama":
        return {
            "llm": {
                "model": f"ollama/{model}",
                "model_tokens": 8192,
                "format": "json",
                "base_url": endpoint or settings.ollama_base_url.replace("/v1", ""),
            },
            "verbose": False,
            "headless": True,
        }
    if provider == "gemini":
        return {
            "llm": {
                "model": f"google_genai/{model}",
                "api_key": api_key or settings.gemini_api_key,
            },
            "verbose": False,
            "headless": True,
        }
    if provider == "anthropic":
        return {
            "llm": {
                "model": f"anthropic/{model}",
                "api_key": api_key or settings.anthropic_api_key,
            },
            "verbose": False,
            "headless": True,
        }
    if provider == "deepseek":
        return {
            "llm": {
                "model": f"deepseek/{model}",
                "api_key": api_key or settings.deepseek_api_key,
            },
            "verbose": False,
            "headless": True,
        }
    # openai — and any OpenAI-compatible provider when an endpoint is supplied.
    llm: dict = {
        "model": f"openai/{model}",
        "api_key": api_key or settings.openai_api_key,
    }
    if endpoint:
        llm["base_url"] = endpoint  # Kimi / Groq / OpenRouter / vLLM …
    return {"llm": llm, "verbose": False, "headless": True}


def _extract_cheap(html: str, base_url: str, cfg: dict, mode: str) -> list[dict]:
    """CSS-selector then generic-heuristic extraction (no LLM) — the cheap tiers."""
    soup = BeautifulSoup(html, "html.parser")
    if mode == "css":
        return _extract_css(soup, base_url, cfg)
    items = _extract_css(soup, base_url, cfg) if cfg.get("item_selector") else []
    if len(items) < cfg.get("min_links", 3):
        items = _extract_heuristic(soup, base_url) or items
    return items


def run_listing_crawl(source) -> dict:
    """Discover + persist recent articles from one listing-page source.

    Returns the counts dict ``crawl_source`` expects, including
    ``new_raw_doc_ids`` for the full-text → enrich chain.
    """
    cfg = source.scrapegraph_config or {}
    recency_hours = cfg.get("recency_hours") or DEFAULT_RECENCY_HOURS
    # feed_key (P2-A4) is resolved from the authoritative source_feeds plane inside the
    # SessionLocal block below (it needs a db session); it is unused before then.

    counts = {
        "urls_found": 0,
        "urls_new": 0,
        "urls_duplicate": 0,
        "urls_filtered_out": 0,
        "bytes_downloaded": 0,
        "proxy_used": False,
        "new_raw_doc_ids": [],
    }

    mode = (cfg.get("mode") or "auto").lower()
    min_links = cfg.get("min_links", 3)

    # Official-API sources are served by their public APIs — no scraping.
    if is_clinicaltrials_url(source.url):
        candidates = fetch_recent_trials(source.url, recency_hours)
        status_code, tier_name = 200, "api"
    elif is_openfda_url(source.url):
        candidates = fetch_openfda(source.url, recency_hours)
        status_code, tier_name = 200, "api"
    elif is_sec_url(source.url):
        candidates = fetch_sec_edgar(source.url, recency_hours)
        status_code, tier_name = 200, "api"
    elif is_pubmed_url(source.url):
        candidates = fetch_pubmed(source.url, recency_hours, auth_config=source.auth_config)
        status_code, tier_name = 200, "api"
    else:
        # 1. Stealth-fetch the listing page (HTTP-first unless forced to a browser).
        #    Tier 3 (residential proxy) is metered, so it is opt-in per source — the same
        #    ``requires_proxy`` flag rss_spider and proxy_middleware already respect.
        wants_proxy = bool(getattr(source, "requires_proxy", False))
        res = stealth_fetch(
            source.url,
            force_browser=cfg.get("force_browser", False),
            allow_proxy=wants_proxy,
        )
        if not res.ok:
            raise RuntimeError(
                f"listing fetch failed (status={res.status}, tier={res.tier}, "
                f"blocked={res.blocked})"
            )
        base = res.final_url or source.url

        # 2. Extract candidate article links — hybrid, cheapest-first.
        if mode == "llm":
            candidates = _extract_llm(source, res.html, base)
        else:
            candidates = _extract_cheap(res.html, base, cfg, mode)
            # Too few real articles from a static fetch usually means the listing
            # is JS-rendered — render it in a real browser and try the cheap
            # tiers again.
            if len(candidates) < min_links and res.tier == "http":
                rendered = stealth_fetch(
                    source.url, force_browser=True, allow_proxy=wants_proxy
                )
                if rendered.ok:
                    more = _extract_cheap(
                        rendered.html, rendered.final_url or base, cfg, mode
                    )
                    if len(more) > len(candidates):
                        candidates = more
                        res = rendered
                        base = rendered.final_url or base
            # Still thin and in auto mode → let the LLM read the best HTML.
            if mode == "auto" and len(candidates) < min_links:
                llm = _extract_llm(source, res.html, base)
                if llm:
                    candidates = llm

        counts["bytes_downloaded"] = len(res.html)
        counts["proxy_used"] = res.tier == "browser_proxy"
        status_code, tier_name = res.status, res.tier

        # DOM structure fingerprint — early warning for a breaking parser.
        from app.dom_signature import compute_signature, signatures_differ
        new_sig = compute_signature(res.html)
        if new_sig:
            counts["dom_signature"] = new_sig
            counts["dom_changed"] = signatures_differ(source.dom_signature, new_sig)

    counts["urls_found"] = len(candidates)
    if not candidates:
        logger.info("listing crawl: no candidates from %s", source.url)
        return counts

    # 3. Apply the same user-tunable noise filters as the RSS path.
    with SessionLocal() as db:
        # P2-A4: which feed(s) this source supplies, from the authoritative source_feeds plane
        # (fallback to the legacy scrapegraph_config/therapy_areas derivation). The scalar
        # feed_key stays the canonical-first feed for downstream filter-config + article
        # stamping; fan-out of one article to ALL matching feeds is a later increment (B4).
        feeds = _feed_keys_for_source(db, source, cfg)
        feed_key = feeds[0] if feeds else None
        # B3 EXPANSION (dormant flag-off): the feeds to attach each article to as source_crawl
        # rows on the authoritative article_feeds plane — ALL feeds the source supplies (not just
        # the scalar canonical-first). Resolved ONCE here. Flag OFF -> [] -> no attach (byte-identical).
        from app.config import settings as _settings
        # Content-qualified routing: do NOT surface a crawled article into every feed the (shared)
        # source supplies regardless of content. The scalar feed_key still stamps it and the
        # enrich content-scan PROMOTE creates the real about-ness membership. Set
        # source_crawl_surface_all=True to restore the legacy content-blind firehose surfacing.
        expand_feeds = feeds if (_settings.ingest_nm_expand and _settings.source_crawl_surface_all) else []
        fcfg = load_filter_config(db, feed_key) if feed_key else load_filter_config(db, "")
        allow = load_allowlist(db)
        listing_host = urlparse(source.url).hostname or ""
        # Query-pinned API sources (CT.gov, SEC full-text search) skip the
        # required-topic (include) gate; openFDA enforcement is broad so it keeps
        # the gate (only recalls naming a tracked drug/company pass).
        apply_include_gate = not (
            is_clinicaltrials_url(source.url) or is_sec_url(source.url)
            or is_pubmed_url(source.url)
        )

        for cand in candidates[: MAX_CANDIDATES * 2]:
            if len(counts["new_raw_doc_ids"]) >= MAX_CANDIDATES:
                break
            link = cand["url"]
            # Clean the LISTING title at the source: JS-rendered listing DOMs emit
            # raw "＜![CDATA[ … ]]＞" wrappers and mustache expressions as the anchor
            # text. Previously only the full-text page-title refresh ran clean_title,
            # so a row whose page fetch failed kept the CDATA markers as its headline
            # (and they poison the relevance + dedup gates).
            from crawler.spiders.rss_spider import clean_title as _clean_title
            title = _clean_title(cand.get("title") or "")
            if title == "(untitled)":
                title = (cand.get("title") or "").strip() or "(untitled)"
            # Skip self-links back to the listing index itself.
            if urlparse(link).path.rstrip("/") == urlparse(source.url).path.rstrip("/"):
                continue
            # Skip non-article downloads/decks/transcripts (date-poor boilerplate).
            if _is_non_article(link, title):
                counts["urls_filtered_out"] += 1
                continue

            uh = url_hash(link)
            if db.query(RawDocument.id).filter(RawDocument.url_hash == uh).first():
                counts["urls_duplicate"] += 1
                continue

            if is_blocked_publisher(link, fcfg["blocked_publishers"]):
                counts["urls_filtered_out"] += 1
                continue
            if (
                allow["enabled"]
                and allow["patterns"]
                and not is_allowed_publisher(link, source.name, allow["patterns"])
            ):
                counts["urls_filtered_out"] += 1
                continue
            if has_excluded_keyword(title, fcfg["exclude_keywords"]):
                counts["urls_filtered_out"] += 1
                continue
            # Required-topic gate: when include keywords are set, the title must
            # mention at least one to be kept (skipped for CT.gov, above).
            if apply_include_gate and fcfg["include_keywords"] and not has_included_keyword(
                title, fcfg["include_keywords"]
            ):
                counts["urls_filtered_out"] += 1
                continue
            if is_stale(cand.get("published"), recency_hours):
                counts["urls_filtered_out"] += 1
                continue
            # `raw_documents.url` is VARCHAR(2048). A longer link raised StringDataRightTruncation
            # on INSERT, which escaped to `crawl_source` and failed the WHOLE run — so one
            # tracking-laden URL discarded every other article found on the page AND counted as
            # the publisher failing. Skip the row, keep the page.
            #
            # SKIPPED, never truncated: a cut URL is a DIFFERENT url. It would 404 forever, and it
            # would take a `url_hash` slot that the real link then collides with.
            if len(link) > _MAX_URL_CHARS:
                counts["urls_filtered_out"] += 1
                counts["urls_too_long"] = counts.get("urls_too_long", 0) + 1
                logger.warning(
                    "listing_crawl: skipping %d-char url from %s (limit %d)",
                    len(link), source.url, _MAX_URL_CHARS,
                )
                continue

            raw_doc = RawDocument(
                source_id=source.id,
                url=link,
                url_hash=uh,
                extracted_text=title,
                fetched_at=datetime.now(timezone.utc),
                http_status=status_code,
                content_hash=content_hash(title),
                extraction_method=ExtractionMethod.api,
                word_count=len(title.split()),
                extraction_status=ExtractionStatus.pending,
            )
            db.add(raw_doc)
            db.flush()

            article = Article(
                source_id=source.id,
                raw_doc_id=raw_doc.id,
                url=link,
                canonical_url=link,
                title=title,
                # Link-outs (a company events page linking another firm's release)
                # are attributed to their own domain, not the monitored source.
                publisher=resolve_publisher(link, source.url, source.name),
                published_at=cand.get("published"),
                scraped_at=datetime.now(timezone.utc),
                cleaned_text=title,
                feed_key=feed_key,
                status=ArticleStatus.processing,
            )
            db.add(article)
            db.flush()
            # B3 EXPANSION (dormant flag-off): attach the article to ALL feeds this source
            # supplies as source_crawl rows — source-driven membership (no keyword rule, so
            # rule/priority/group are None). Same txn as the flush. The enrich PROMOTE leaves
            # these (it DELETEs only content_scan); the DERIVE unions them into content_indications.
            # Flag OFF -> expand_feeds == [] -> no-op (byte-identical, gate probe stays 0).
            if expand_feeds:
                from app.membership import attach_article_to_feeds
                attach_article_to_feeds(db, article.id, [
                    {"feed_key": fk, "routing_basis": "source_crawl"} for fk in expand_feeds
                ])

            counts["new_raw_doc_ids"].append(str(raw_doc.id))
            counts["urls_new"] += 1

        db.commit()

    logger.info(
        "listing crawl %s: found=%s new=%s dup=%s filtered=%s (tier=%s)",
        source.url,
        counts["urls_found"],
        counts["urls_new"],
        counts["urls_duplicate"],
        counts["urls_filtered_out"],
        tier_name,
    )
    return counts

"""Shared crawl primitives — URL normalisation, hashing and the Scrapy base spider.

These helpers are the single source of truth for the three dedup keys:

* ``url_hash``     — SHA-256 of the normalised URL (URL-level dedup).
* ``content_hash`` — SHA-256 of the first 2000 cleaned chars (content-level dedup).

Semantic dedup happens later, post-filter, via pgvector — never here.
"""
from __future__ import annotations

import hashlib
import re
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

import scrapy

# Query params stripped before hashing — tracking junk that does not change content.
# (Anything with a `utm_` prefix is stripped too, via _TRACKING_PREFIXES.)
_TRACKING_PARAMS = {
    "utm_source", "utm_medium", "utm_campaign", "utm_term", "utm_content",
    "gclid", "fbclid", "mc_cid", "mc_eid", "ref", "source",
    # PubMed's RSS/link stamps, and Google's SERP-redirect bookkeeping — these vary
    # per-link for the SAME article and were splitting one story into two rows.
    "fc", "ff", "v", "cd", "usg", "rct", "sa", "ved", "oi", "sca_esv", "esrc",
    "mkt_tok", "_hsenc", "_hsmi", "igshid", "si", "spm", "cmp", "at_medium",
}
_TRACKING_PREFIXES = ("utm_",)

# Redirector hosts whose ?url=/?q= param carries the REAL target. Two Google-Alert
# links to one story differ only in their `cd=` stamp, so hashing the wrapper made
# them distinct; unwrap to the target before hashing.
_REDIRECT_TARGET_PARAMS = ("url", "q")

# Hosts where the PATH alone canonically identifies the resource, so the query is
# pure search context that must not fork the dedup key:
#   clinicaltrials.gov/study/NCT05768139?term=…&aggFilters=…  (one trial)
#   pubmed.ncbi.nlm.nih.gov/42411075/?utm_…&fc=…&v=…          (one article)
_PATH_CANONICAL = (
    ("clinicaltrials.gov", "/study/"),
    ("pubmed.ncbi.nlm.nih.gov", "/"),
)

# europa.eu (notably EMA) serves the SAME document under a per-language path prefix
# — /en/media/74517, /hr/media/74517, /pt/media/74517, … — so ONE regulatory doc
# (a PRAC agenda, an approval) forked into up to 24 feed rows. The numeric doc path
# (/media/74517) is the canonical id, so strip a leading EU-language segment for
# these hosts before hashing. Constrained to real EU/EEA language codes so a genuine
# 2-char path segment (there are none on europa.eu) can never be mistaken for one.
_EU_LANGS = frozenset(
    "bg cs da de el en es et fi fr ga hr hu it lt lv mt nl pl pt ro sk sl sv is no".split()
)
_LANG_PREFIX = re.compile(r"/([a-z]{2})(?:/|$)")


def _bare_host(netloc: str) -> str:
    h = netloc.lower()
    return h[4:] if h.startswith("www.") else h


def _strip_eu_lang_prefix(host: str, path: str) -> str:
    """Drop a leading ``/<eu-lang>/`` segment from europa.eu paths so the same
    document served in many languages collapses to one canonical resource."""
    if not _bare_host(host).endswith("europa.eu"):
        return path
    m = _LANG_PREFIX.match(path)
    if m and m.group(1) in _EU_LANGS:
        return path[m.end(1):] or "/"
    return path


def _unwrap_redirect(url: str) -> str:
    """Resolve a Google-style redirector to its target (bounded, best-effort)."""
    for _ in range(3):
        p = urlparse(url)
        if _bare_host(p.netloc).endswith("google.com") and p.path.startswith("/url"):
            q = dict(parse_qsl(p.query, keep_blank_values=False))
            target = next(
                (q[k] for k in _REDIRECT_TARGET_PARAMS if q.get(k, "").startswith("http")),
                None,
            )
            if target:
                url = target
                continue
        break
    return url


def _query_is_canonical_noise(host: str, path: str) -> bool:
    bare = _bare_host(host)
    for h, prefix in _PATH_CANONICAL:
        same_host = bare == h or bare.endswith("." + h)
        if same_host and path.startswith(prefix):
            # pubmed: only a numeric article path (/42411075), not /?term=… search pages
            if h.startswith("pubmed") and not re.fullmatch(r"/\d+/?", path):
                continue
            return True
    return False


def normalize_url(url: str) -> str:
    """Return a canonical URL: redirector unwrapped, lowercased/``www.``-stripped host,
    no fragment, no tracking params, no trailing slash, and no query at all for hosts
    whose path is the canonical id. This is the input to ``url_hash``.

    Without this, ONE story became TWO feed rows whenever a link carried a different
    query stamp — a CT.gov study reached via ``?term=…&aggFilters=…``, a PubMed article
    via ``?utm_…&fc=…``, or a Google-Alert redirect differing only in ``cd=``."""
    parsed = urlparse(_unwrap_redirect(url.strip()))
    netloc = _bare_host(parsed.netloc)
    path = _strip_eu_lang_prefix(netloc, parsed.path.rstrip("/") or "/")
    if _query_is_canonical_noise(netloc, path):
        query = ""
    else:
        query_pairs = [
            (k, v)
            for k, v in parse_qsl(parsed.query, keep_blank_values=False)
            if k.lower() not in _TRACKING_PARAMS
            and not k.lower().startswith(_TRACKING_PREFIXES)
        ]
        query = urlencode(sorted(query_pairs))
    return urlunparse((parsed.scheme.lower(), netloc, path, "", query, ""))


def url_hash(url: str) -> str:
    """SHA-256 hex digest of the normalised URL."""
    return hashlib.sha256(normalize_url(url).encode("utf-8")).hexdigest()


def content_hash(text: str) -> str:
    """SHA-256 hex digest of the first 2000 chars of cleaned text."""
    cleaned = re.sub(r"\s+", " ", (text or "")).strip().lower()
    return hashlib.sha256(cleaned[:2000].encode("utf-8")).hexdigest()


class BaseSpider(scrapy.Spider):
    """Base Scrapy spider carrying the source row and the dedup helpers.

    Concrete spiders (generic, custom) subclass this. ``source_row`` is the
    ORM Source the spider is crawling and drives per-domain politeness.
    """

    name = "base"

    def __init__(self, source_row=None, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self.source_row = source_row
        if source_row is not None:
            self.start_urls = [source_row.url]
            # Per-domain rate limiting is derived from the source config.
            rate = max(source_row.rate_limit_per_minute or 10, 1)
            self.custom_settings = {
                "DOWNLOAD_DELAY": 60.0 / rate,
                "ROBOTSTXT_OBEY": bool(source_row.respect_robots_txt),
            }

    # Expose the hashing helpers as methods for convenience in spiders.
    normalize_url = staticmethod(normalize_url)
    url_hash = staticmethod(url_hash)
    content_hash = staticmethod(content_hash)

    def parse(self, response, **kwargs):  # pragma: no cover - overridden downstream
        raise NotImplementedError("Concrete spiders must implement parse().")

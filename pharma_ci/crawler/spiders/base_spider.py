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
_TRACKING_PARAMS = {
    "utm_source", "utm_medium", "utm_campaign", "utm_term", "utm_content",
    "gclid", "fbclid", "mc_cid", "mc_eid", "ref", "source",
}


def normalize_url(url: str) -> str:
    """Return a canonical URL: lowercased host, no fragment, no tracking params,
    no trailing slash. This is the input to ``url_hash``."""
    parsed = urlparse(url.strip())
    netloc = parsed.netloc.lower()
    path = parsed.path.rstrip("/") or "/"
    query_pairs = [
        (k, v)
        for k, v in parse_qsl(parsed.query, keep_blank_values=False)
        if k.lower() not in _TRACKING_PARAMS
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

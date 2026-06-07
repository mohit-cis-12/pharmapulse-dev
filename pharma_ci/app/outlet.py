"""Publisher/outlet helpers — derive the true outlet from an article URL.

Used to keep provenance honest when a listing/scrapy source links out to another
site (e.g. a company's events page linking a *different* company's press
release): the article should be attributed to its own domain, not the monitored
source that happened to surface it.
"""
from __future__ import annotations

from urllib.parse import urlparse


def outlet_from_url(url: str | None) -> str | None:
    """A clean outlet label from a URL host (lowercase, ``www.`` stripped).

    e.g. ``https://www.novonordisk.com/news/...`` → ``novonordisk.com``.
    """
    if not url:
        return None
    host = (urlparse(url).hostname or "").lower()
    if host.startswith("www."):
        host = host[4:]
    return host or None


def _registrable(host: str) -> str:
    """Best-effort registrable domain (last two labels) for comparison."""
    parts = (host or "").split(".")
    return ".".join(parts[-2:]) if len(parts) >= 2 else host


def same_site(url_a: str | None, url_b: str | None) -> bool:
    """True when two URLs share a registrable domain (so one is not a link-out)."""
    a = outlet_from_url(url_a)
    b = outlet_from_url(url_b)
    if not a or not b:
        return False
    return _registrable(a) == _registrable(b)


def resolve_publisher(article_url: str | None, source_url: str | None, source_name: str | None) -> str | None:
    """Attribute an article to its real outlet.

    If the article lives on the same site as the monitored source, keep the
    curated ``source_name``; otherwise it's a link-out — use the article's own
    domain so we never mislabel a Novo press release as "Akero — Events".
    """
    if article_url and source_url and not same_site(article_url, source_url):
        return outlet_from_url(article_url) or source_name
    return source_name

"""Scrapy downloader middleware — proxy-pool rotation.

At 1000 sources / ~10k fetches a day, high-volume and bot-hostile domains must
be routed through a rotating proxy pool to avoid IP blocks. Sources opt in via
``Source.requires_proxy`` / ``Source.proxy_group``; requests carry a
``requires_proxy`` meta flag.
"""
from __future__ import annotations

import base64
import logging

from crawler.stealth_fetcher import proxy_settings_dict

logger = logging.getLogger(__name__)


class ProxyMiddleware:
    """Attach a proxy (and auth header) to requests that ask for one."""

    def __init__(self) -> None:
        # Resolved through the shared validator rather than read from settings directly, so a
        # placeholder endpoint cannot reach a request. Read once: a Scrapy middleware is
        # constructed per crawl, which is exactly the refresh cadence we want.
        cfg = proxy_settings_dict() or {}
        self.proxy_url = cfg.get("server") or ""
        self.username = cfg.get("username") or ""
        self.password = cfg.get("password") or ""

    @classmethod
    def from_crawler(cls, crawler):  # noqa: D102 - Scrapy hook
        return cls()

    def process_request(self, request, spider):
        """Route opted-in requests through the proxy pool."""
        if not self.proxy_url:
            return None
        # Only proxy requests explicitly flagged by the spider / source config.
        if not request.meta.get("requires_proxy"):
            return None

        request.meta["proxy"] = self.proxy_url
        if self.username and self.password:
            creds = f"{self.username}:{self.password}".encode("utf-8")
            request.headers["Proxy-Authorization"] = (
                b"Basic " + base64.b64encode(creds)
            )
        logger.debug("Routing %s through proxy pool", request.url)
        return None

    def process_exception(self, request, exception, spider):
        """On a proxied failure, mark the request for a fresh proxy on retry."""
        if request.meta.get("proxy"):
            logger.warning(
                "Proxy request failed (%s): %s", exception.__class__.__name__,
                request.url,
            )
            request.meta.pop("proxy", None)
        return None

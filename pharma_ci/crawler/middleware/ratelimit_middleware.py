"""Scrapy downloader middleware — per-domain politeness / rate limiting.

Scrapy's global DOWNLOAD_DELAY is too blunt for 1000 heterogeneous sources:
a regulator may tolerate 60 req/min while a fragile site needs 2. This
middleware enforces a per-domain minimum gap between requests.
"""
from __future__ import annotations

import logging
import time
from collections import defaultdict
from urllib.parse import urlparse

from twisted.internet import defer, reactor

logger = logging.getLogger(__name__)

# Fallback when a request carries no explicit per-source rate limit.
DEFAULT_RATE_PER_MINUTE = 10


class RateLimitMiddleware:
    """Throttle requests so each domain stays within its allowed rate."""

    def __init__(self) -> None:
        # domain -> unix timestamp at which the next request may proceed.
        self._next_allowed: dict[str, float] = defaultdict(float)

    @classmethod
    def from_crawler(cls, crawler):  # noqa: D102 - Scrapy hook
        return cls()

    @staticmethod
    def _domain(url: str) -> str:
        return urlparse(url).netloc.lower()

    def process_request(self, request, spider):
        """Delay a request if its domain was hit too recently.

        ``rate_limit_per_minute`` is read from request.meta (populated from the
        Source row); the gap between requests is ``60 / rate`` seconds.
        """
        domain = self._domain(request.url)
        rate = request.meta.get("rate_limit_per_minute", DEFAULT_RATE_PER_MINUTE)
        min_gap = 60.0 / max(rate, 1)

        now = time.monotonic()
        earliest = self._next_allowed[domain]
        if now < earliest:
            wait = earliest - now
            self._next_allowed[domain] = earliest + min_gap
            logger.debug("Rate-limiting %s for %.2fs", domain, wait)
            deferred = defer.Deferred()
            reactor.callLater(wait, deferred.callback, None)
            return deferred

        self._next_allowed[domain] = now + min_gap
        return None

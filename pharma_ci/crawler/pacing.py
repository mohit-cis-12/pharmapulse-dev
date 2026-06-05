"""Human-pacing helpers for outbound scrape requests.

Every outgoing HTTP request in the scrape path should call :func:`human_pause`
before firing. The distribution is *weighted* (not uniform) so request timing
mimics a real reader: most pauses are short, but a fraction are long enough
that no burst looks mechanical.

A separate :func:`maybe_macro_pause` enforces a hard ceiling — after 12
requests in 60 seconds the worker takes a 30-60 s break before continuing.
This prevents sustained bursts even if individual pauses happen to be short.

Both helpers share a small Redis-backed counter so the rate limit applies
across a multi-worker Celery fleet, not just within one process.
"""
from __future__ import annotations

import logging
import random
import time

import redis

from app.config import settings

logger = logging.getLogger(__name__)

# Connect lazily — the module is imported by Celery workers that may run
# before Redis is reachable, so don't crash at import time if it isn't.
_redis_client: redis.Redis | None = None


def _redis() -> redis.Redis | None:
    """Return a process-wide Redis client, or None if Redis is unreachable."""
    global _redis_client
    if _redis_client is None:
        try:
            _redis_client = redis.Redis.from_url(
                settings.redis_url, socket_timeout=2, socket_connect_timeout=2
            )
            _redis_client.ping()
        except Exception as exc:  # noqa: BLE001
            logger.warning("pacing: Redis unreachable (%s) — pacing falls back to local timing", exc)
            _redis_client = None
    return _redis_client


def human_pause() -> None:
    """Pause for a human-like duration before the next request.

    Weighted random distribution:

    * 60% of calls: 2-4 s   (normal reader pace)
    * 25% of calls: 5-8 s   (skimming, taking a breath)
    * 10% of calls: 10-15 s (got distracted, opened another tab)
    *  5% of calls: 20-40 s (came back from a break)
    """
    bucket = random.random()
    if bucket < 0.60:
        delay = random.uniform(2.0, 4.0)
    elif bucket < 0.85:
        delay = random.uniform(5.0, 8.0)
    elif bucket < 0.95:
        delay = random.uniform(10.0, 15.0)
    else:
        delay = random.uniform(20.0, 40.0)
    time.sleep(delay)


def maybe_macro_pause(scope: str = "global") -> None:
    """Enforce a hard ceiling of ~12 requests per 60 s per scope.

    Increments a Redis counter keyed by ``scope`` with a 60 s TTL. When the
    counter exceeds 12, sleep 30-60 s and reset the counter. ``scope`` lets
    callers separate rate budgets (e.g. ``"google"`` vs ``"publisher"``).

    Falls back to a no-op if Redis is unreachable so a transient infra issue
    doesn't break the crawl path.
    """
    client = _redis()
    if client is None:
        return
    key = f"pacing:rate:{scope}"
    try:
        count = client.incr(key)
        if count == 1:
            client.expire(key, 60)
        if count > 12:
            cooldown = random.uniform(30.0, 60.0)
            logger.info(
                "pacing: macro cooldown %.1fs (scope=%s, count=%d)", cooldown, scope, count
            )
            time.sleep(cooldown)
            client.delete(key)
    except Exception as exc:  # noqa: BLE001
        logger.warning("pacing: macro pause skipped (%s)", exc)


# A small pool of realistic, current desktop browser User-Agents. Picked at
# random per outgoing request so the worker doesn't present a single static
# fingerprint to publishers / Google.
_UA_POOL: list[str] = [
    # Chrome on Windows
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
    # Chrome on macOS
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
    # Firefox on Windows
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:125.0) "
    "Gecko/20100101 Firefox/125.0",
    # Edge on Windows
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36 Edg/124.0.0.0",
    # Safari on macOS
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 "
    "(KHTML, like Gecko) Version/17.4 Safari/605.1.15",
]


def pick_user_agent() -> str:
    """Return one of the pool's UAs at random."""
    return random.choice(_UA_POOL)

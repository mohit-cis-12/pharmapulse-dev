"""Stealth fetch — a Scrapling-based replacement for raw ``httpx``.

The old fetch path (``httpx.get`` + a rotating User-Agent) gets bot-flagged
because ``httpx`` carries a dead-giveaway TLS/HTTP fingerprint and runs no
JavaScript. This module escalates through three tiers, stopping at the cheapest
one that returns a real page:

* **Tier 1 — ``http``**          Scrapling ``Fetcher`` (curl_cffi). Spoofs a real
  Chrome TLS/JA3 + HTTP2 fingerprint and browser headers. No browser process,
  so it's fast and cheap — handles the large majority of publisher articles.
* **Tier 2 — ``browser``**       Scrapling ``StealthyFetcher`` (patched Chromium
  + browserforge fingerprints). Runs JS and can ``solve_cloudflare``. Used when
  Tier 1 is blocked, or forced for known-JS sources (Google News).
* **Tier 3 — ``browser_proxy``** Tier 2 routed through the residential proxy pool
  (``PROXY_POOL_*`` in ``.env``). Last resort when even the stealth browser is
  blocked from our datacenter IP. **Opt-in per source and off by default**: the
  bandwidth is metered, so it runs only for sources flagged ``requires_proxy``.
  A placeholder endpoint is rejected outright — see :func:`_proxy_unusable_reason`,
  which exists because production ran for months with the shipped template
  ``http://proxy-provider:port`` while a truthiness check reported it "configured".

Every call returns a normalised :class:`FetchResult` so callers don't care which
tier produced the page.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass

from app.config import settings

logger = logging.getLogger(__name__)

# Browser tier waits are in milliseconds; the HTTP tier in seconds.
_HTTP_TIMEOUT_S = 20
_BROWSER_TIMEOUT_MS = 35_000

# Substrings that betray an anti-bot interstitial even behind an HTTP 200.
_BLOCK_MARKERS = (
    "just a moment",
    "checking your browser",
    "cf-browser-verification",
    "cf_chl_",
    "/cdn-cgi/challenge-platform",
    "enable javascript and cookies",
    "please enable javascript",
    "unusual traffic",
    "are you a robot",
    "captcha-delivery",
    "px-captcha",
    "access denied",
    "request unsuccessful",
)

# HTTP statuses that mean "blocked / rate-limited" rather than "really gone".
_BLOCK_STATUSES = frozenset({401, 403, 406, 407, 409, 423, 429})

# Statuses a *proxy* emits about itself, not about the page behind it. These say our pool is
# misconfigured, out of credit, or refusing us — never that the publisher is unreachable.
_PROXY_LAYER_STATUSES = frozenset({407, 502, 503, 504})

# Markers that specifically indicate a Cloudflare challenge (vs a generic block).
_CLOUDFLARE_MARKERS = (
    "just a moment", "cf-chl", "/cdn-cgi/challenge", "cloudflare",
    "cf-browser-verification",
)


def _is_cloudflare(html: str) -> bool:
    """True if ``html`` looks like a Cloudflare interstitial / challenge page."""
    head = (html or "")[:4000].lower()
    return any(m in head for m in _CLOUDFLARE_MARKERS)


@dataclass(slots=True)
class FetchResult:
    """Normalised outcome of a stealth fetch, tier-agnostic."""

    html: str = ""
    status: int = 0
    final_url: str = ""
    blocked: bool = False
    tier: str = "failed"
    error: str | None = None
    # Set when the response was a PDF (regulator docs, IR static-files): ``body``
    # holds the raw bytes for the caller to text-extract (pymupdf).
    is_pdf: bool = False
    body: bytes = b""

    @property
    def ok(self) -> bool:
        """True when we got usable content (HTML page or a PDF), not blocked."""
        has_content = bool(self.html) or (self.is_pdf and bool(self.body))
        return has_content and not self.blocked and 200 <= self.status < 400


#: Hosts and credentials the shipped ``.env.example`` carries. Production was found running with
#: every one of them: ``PROXY_POOL_URL=http://proxy-provider:port`` and 15-character
#: ``your_proxy_user`` / ``your_proxy_pass``. Nothing was ever bought.
_PLACEHOLDER_HOSTS = frozenset({
    "proxy-provider", "your_proxy_host", "proxy.example.com", "example.com", "changeme",
})
_PLACEHOLDER_CREDS = frozenset({
    "your_proxy_user", "your_proxy_pass", "username", "password", "changeme",
})

#: Warn once per reason, not once per fetch — a blocked-source sweep would otherwise emit
#: thousands of identical lines and bury the one that matters.
_warned_reasons: set[str] = set()


def _proxy_unusable_reason() -> str | None:
    """Why the configured pool cannot be used, or ``None`` when it is fit to use.

    **Truthiness is not configuration.** Both gates here used to read
    ``if settings.proxy_pool_enabled and settings.proxy_pool_url``, and the placeholder
    ``"http://proxy-provider:port"`` is a perfectly truthy string. So flipping
    ``PROXY_POOL_ENABLED=true`` against the shipped template would have sent tier 3 at a host
    that does not resolve — paying a full browser launch on *every* blocked fetch, silently
    falling back, and reporting success-shaped nothing. That is the exact
    "looks configured, does nothing" failure this crawler keeps being bitten by, so the
    placeholder is rejected explicitly rather than left to fail at connect time.
    """
    url = (settings.proxy_pool_url or "").strip()
    if not url:
        return "PROXY_POOL_URL is empty"

    from urllib.parse import urlparse

    parsed = urlparse(url if "://" in url else f"http://{url}")
    host = (parsed.hostname or "").lower()
    if not host:
        return f"PROXY_POOL_URL has no host: {url!r}"
    if host in _PLACEHOLDER_HOSTS:
        return f"PROXY_POOL_URL is the shipped placeholder host {host!r} — no pool was purchased"
    try:
        port = parsed.port                      # raises when the port is the literal 'port'
    except ValueError:
        return f"PROXY_POOL_URL has a non-numeric port — it is still the template: {url!r}"
    if port is None:
        return f"PROXY_POOL_URL has no port: {url!r}"
    if (settings.proxy_username or "").strip().lower() in _PLACEHOLDER_CREDS:
        return "PROXY_USERNAME is the shipped placeholder value"
    if (settings.proxy_password or "").strip().lower() in _PLACEHOLDER_CREDS:
        return "PROXY_PASSWORD is the shipped placeholder value"
    return None


def _proxy_configured() -> bool:
    """True when the pool is switched on AND its endpoint is real.

    A cleanly-disabled pool is the normal state and logs nothing. The loud path is the dangerous
    one: someone set ``PROXY_POOL_ENABLED=true``, believes tier 3 is working, and it is not.
    """
    if not settings.proxy_pool_enabled:
        return False
    reason = _proxy_unusable_reason()
    if reason is None:
        return True
    if reason not in _warned_reasons:
        _warned_reasons.add(reason)
        logger.error(
            "proxy pool is ENABLED but unusable — tier 3 stays off. %s. "
            "Run scripts/preflight_proxy_pool.py after configuring a real provider.", reason,
        )
    return False


def proxy_url_for_requests() -> str | None:
    """A ``http://user:pass@host:port`` proxy URL for plain HTTP clients, or ``None``.

    Shared with ``rss_spider``, which previously read ``settings.proxy_pool_url`` directly and so
    (a) would have used the placeholder and (b) dropped ``PROXY_USERNAME``/``PROXY_PASSWORD``
    on the floor — an authenticating pool would have answered every RSS fetch with a 407.
    """
    if not _proxy_configured():
        return None
    url = settings.proxy_pool_url
    if settings.proxy_username and "@" not in url:
        scheme, _, rest = url.partition("://")
        if rest:
            return f"{scheme}://{settings.proxy_username}:{settings.proxy_password}@{rest}"
        return f"http://{settings.proxy_username}:{settings.proxy_password}@{url}"
    return url


def proxy_settings_dict() -> dict | None:
    """A ``{server, username, password}`` proxy dict, or ``None`` when unusable.

    Playwright's shape, and also what ``ProxyMiddleware`` needs (Scrapy wants the bare endpoint
    in ``meta['proxy']`` with the credentials in a ``Proxy-Authorization`` header).
    """
    if not _proxy_configured():
        return None
    proxy: dict[str, str] = {"server": settings.proxy_pool_url}
    if settings.proxy_username:
        proxy["username"] = settings.proxy_username
        proxy["password"] = settings.proxy_password
    return proxy


def _looks_blocked(status: int, html: str) -> bool:
    """Heuristic: did we get an anti-bot wall instead of the real page?"""
    if status in _BLOCK_STATUSES or status >= 500:
        return True
    # A 200 with almost no HTML is usually a JS-only shell or a soft block.
    if status == 200 and len(html) < 500:
        return True
    head = html[:4000].lower()
    return any(marker in head for marker in _BLOCK_MARKERS)


def _http_fetch(url: str, *, proxy: str | None = None) -> FetchResult:
    """Tier 1: curl_cffi HTTP with a spoofed Chrome TLS fingerprint."""
    from scrapling.fetchers import Fetcher

    try:
        resp = Fetcher.get(
            url,
            impersonate="chrome",       # real Chrome TLS/JA3 + HTTP2 fingerprint
            stealthy_headers=True,      # full, ordered browser header set
            timeout=_HTTP_TIMEOUT_S,    # curl_cffi default-follows redirects ("safe")
            proxy=proxy,
        )
    except Exception as exc:  # noqa: BLE001 — never let a fetch kill the task
        logger.warning("stealth http tier failed for %s: %s", url, exc)
        return FetchResult(tier="http", error=str(exc))

    status = int(resp.status or 0)
    final_url = str(resp.url or url)

    # PDF detection (content-type or the %PDF magic) — the curl_cffi tier returns
    # the raw bytes, which the browser tier can't (it renders a PDF viewer).
    ctype = ""
    try:
        for k, v in (resp.headers or {}).items():
            if str(k).lower() == "content-type":
                ctype = str(v).lower()
                break
    except Exception:  # noqa: BLE001
        pass
    body = b""
    try:
        body = bytes(resp.body or b"")
    except Exception:  # noqa: BLE001
        body = b""
    if "pdf" in ctype or body[:5].startswith(b"%PDF") or final_url.lower().endswith(".pdf"):
        return FetchResult(
            status=status, final_url=final_url, tier="http", is_pdf=True, body=body,
        )

    html = str(resp.html_content or "")
    return FetchResult(
        html=html,
        status=status,
        final_url=final_url,
        blocked=_looks_blocked(status, html),
        tier="http",
    )


def _browser_fetch(
    url: str, *, solve_cloudflare: bool, proxy: dict | None = None
) -> FetchResult:
    """Tier 2/3: stealth browser that runs JS and (optionally) solves Cloudflare."""
    from scrapling.fetchers import StealthyFetcher

    tier = "browser_proxy" if proxy else "browser"
    try:
        resp = StealthyFetcher.fetch(
            url,
            headless=True,
            network_idle=True,
            timeout=_BROWSER_TIMEOUT_MS,
            solve_cloudflare=solve_cloudflare,
            google_search=True,         # present a Google referer, like a real click
            disable_resources=True,     # skip fonts/images/media for speed
            block_ads=True,
            proxy=proxy,
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning("stealth %s tier failed for %s: %s", tier, url, exc)
        return FetchResult(tier=tier, error=str(exc))

    html = str(resp.html_content or "")
    status = int(resp.status or 0)
    return FetchResult(
        html=html,
        status=status,
        final_url=str(resp.url or url),
        blocked=_looks_blocked(status, html),
        tier=tier,
    )


def stealth_fetch(
    url: str,
    *,
    force_browser: bool = False,
    allow_proxy: bool = False,
) -> FetchResult:
    """Fetch ``url`` as stealthily as needed, escalating only on a block.

    :param force_browser: Skip the HTTP tier and go straight to the stealth
        browser. Set for known-JS / heavily-protected sources (e.g. Google News).
    :param allow_proxy: Permit the final proxied browser tier. **Defaults to
        off**, because residential proxy bandwidth is metered and this function
        is called once per article as well as once per listing — an
        always-on tier 3 would bill the whole platform for the ~28 sources that
        actually need it. Callers that hold a :class:`~app.models.source.Source`
        pass ``source.requires_proxy``, the same per-source opt-in that
        ``rss_spider`` and ``middleware.proxy_middleware`` already honour.
    :returns: A :class:`FetchResult`; check ``.ok`` before trusting ``.html``.

    The browser tiers always run with ``solve_cloudflare=True``: we only reach
    them after the cheap HTTP tier was blocked, so a challenge is likely and a
    no-op is cheap when there isn't one.
    """
    # Tier 1 — fast HTTP, unless the caller forces the browser.
    prior_html = ""
    if not force_browser:
        result = _http_fetch(url)
        if result.ok:
            return result
        prior_html = result.html
        logger.info(
            "stealth: HTTP tier %s for %s (status=%s) — escalating to browser",
            "blocked" if result.blocked else "empty",
            url,
            result.status,
        )

    # Tier 2 — stealth browser. Only ask it to solve Cloudflare when we actually
    # saw a challenge, so ordinary sites don't pay the challenge-search cost (or
    # log a spurious "no challenge found" error).
    solve = _is_cloudflare(prior_html)
    result = _browser_fetch(url, solve_cloudflare=solve)
    if result.ok:
        return result
    # Didn't expect Cloudflare but the rendered page is a challenge — retry solving.
    if not solve and _is_cloudflare(result.html):
        retried = _browser_fetch(url, solve_cloudflare=True)
        if retried.ok:
            return retried
        result = retried

    # Tier 3 — stealth browser through the residential proxy pool.
    proxy = proxy_settings_dict() if allow_proxy else None
    if proxy is not None:
        logger.info("stealth: browser blocked for %s — retrying via proxy pool", url)
        proxied = _browser_fetch(
            url, solve_cloudflare=_is_cloudflare(result.html), proxy=proxy
        )
        if proxied.ok:
            return proxied
        # A proxy-LAYER failure is ours, not the publisher's, and must not overwrite what the
        # publisher actually said. `if proxied.ok or proxied.status` used to return it anyway, so
        # a misconfigured pool would stamp "407" over every real 403/404 in
        # `source_crawl_runs.error` — destroying the very attribution the crawl-error fix exists
        # to protect, and making a billing/credentials problem look like 28 dead publishers.
        if proxied.status in _PROXY_LAYER_STATUSES or not proxied.status:
            logger.error(
                "proxy pool failed at the proxy layer for %s (status=%s, error=%s) — keeping the "
                "publisher's own result. Check the pool's credentials and balance.",
                url, proxied.status, proxied.error,
            )
            return result
        return proxied

    return result

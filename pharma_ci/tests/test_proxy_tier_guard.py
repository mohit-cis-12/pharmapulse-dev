"""A placeholder proxy must behave as DISABLED, and tier 3 must cost only what it was asked to.

Production was measured on 2026-08-17 running the shipped template in every proxy field:

    PROXY_POOL_URL=http://proxy-provider:port     PROXY_USERNAME/PASSWORD=your_proxy_user/pass

and every gate in the crawler tested that string for *truthiness*, which it passes. So a probe
asking "is the proxy configured?" answered YES for months while no provider had ever been bought.
Had anyone set ``PROXY_POOL_ENABLED=true`` on the strength of that answer, tier 3 would have fired
at a host that does not resolve on **every** blocked fetch — a full browser launch each time,
silently falling back, reporting nothing. These fixtures pin that shut.

The second half pins COST. ``stealth_fetch`` is called once per article as well as once per
listing, and residential bandwidth is billed per GB, so tier 3 defaults to OFF and runs only for
sources explicitly flagged ``requires_proxy`` — the same opt-in ``rss_spider`` and
``ProxyMiddleware`` already honoured but ``stealth_fetch`` ignored.

Static + unit: no network, no browser, no proxy. That is the only reason this can be guarded.

    docker compose -p pharmaci_staging run --rm --no-deps api python tests/test_proxy_tier_guard.py
"""
from __future__ import annotations

import ast
import inspect
import sys
from contextlib import contextmanager
from pathlib import Path

from app.config import settings
from crawler.stealth_fetcher import (
    _proxy_configured,
    _proxy_unusable_reason,
    proxy_settings_dict,
    proxy_url_for_requests,
    stealth_fetch,
)

_ROOT = Path(__file__).resolve().parent.parent
FAILURES: list[str] = []


def check(name: str, cond: bool, detail: str = "") -> None:
    print(f"  [{'PASS' if cond else 'FAIL'}] {name}" + (f"  ({detail})" if detail else ""))
    if not cond:
        FAILURES.append(name)


def reads_setting(path: Path, attr: str) -> bool:
    """True if this module actually READS ``settings.<attr>`` in code.

    Deliberately AST-based, not a substring search: these files carry comments explaining the
    old ``settings.proxy_pool_url`` behaviour and why it was wrong, and that prose is worth
    keeping. A grep would fail the file for documenting its own history.
    """
    tree = ast.parse(path.read_text(encoding="utf-8"))
    return any(
        isinstance(n, ast.Attribute) and n.attr == attr
        and isinstance(n.value, ast.Name) and n.value.id == "settings"
        for n in ast.walk(tree)
    )


@contextmanager
def proxy_env(*, enabled=True, url="", user="", pw=""):
    """Temporarily pose as a given proxy configuration."""
    old = (settings.proxy_pool_enabled, settings.proxy_pool_url,
           settings.proxy_username, settings.proxy_password)
    settings.proxy_pool_enabled, settings.proxy_pool_url = enabled, url
    settings.proxy_username, settings.proxy_password = user, pw
    try:
        yield
    finally:
        (settings.proxy_pool_enabled, settings.proxy_pool_url,
         settings.proxy_username, settings.proxy_password) = old


#: Exactly what production was found carrying.
PROD_AS_FOUND = dict(url="http://proxy-provider:port", user="your_proxy_user",
                     pw="your_proxy_pass")
#: A plausible real residential gateway.
REAL = dict(url="http://gate.smartproxy.com:7000", user="u-real-42", pw="s3cr3t-value")


def main() -> int:
    print("-- the exact configuration production was found running --")
    with proxy_env(**PROD_AS_FOUND):
        reason = _proxy_unusable_reason()
        check("it is rejected", reason is not None, reason or "")
        check("the reason names the placeholder, so the operator knows what to do",
              "placeholder" in (reason or "").lower())
        check("_proxy_configured is False even with the flag ON", _proxy_configured() is False,
              "this is the whole fix: enabling it must NOT arm tier 3")
        check("no proxy dict is handed to the browser", proxy_settings_dict() is None)
        check("no proxy url is handed to httpx", proxy_url_for_requests() is None)

    print("\n-- each template field is caught on its own, not just the combination --")
    with proxy_env(url="http://proxy-provider:8080", **{"user": "real", "pw": "real"}):
        check("placeholder HOST alone is rejected", _proxy_unusable_reason() is not None)
    with proxy_env(url="http://gate.provider.com:port", user="real", pw="real"):
        r = _proxy_unusable_reason()
        check("non-numeric PORT alone is rejected", r is not None, r or "")
        check("...and that is what urlparse().port raises ValueError on",
              "port" in (r or "").lower(),
              "the tell that exposed this: ValueError: Port could not be cast to integer")
    with proxy_env(url="http://gate.real.com:7000", user="your_proxy_user", pw="real"):
        check("placeholder USERNAME alone is rejected", _proxy_unusable_reason() is not None)
    with proxy_env(url="http://gate.real.com:7000", user="real", pw="your_proxy_pass"):
        check("placeholder PASSWORD alone is rejected", _proxy_unusable_reason() is not None)
    with proxy_env(url="", user="", pw=""):
        check("an empty url is rejected", _proxy_unusable_reason() is not None)

    print("\n-- a REAL pool is accepted, and carries its credentials --")
    with proxy_env(**REAL):
        check("a realistic endpoint passes", _proxy_unusable_reason() is None)
        check("_proxy_configured is True", _proxy_configured() is True)
        d = proxy_settings_dict() or {}
        check("the browser dict carries server+username+password",
              d.get("server") == REAL["url"] and d.get("username") == REAL["user"]
              and d.get("password") == REAL["pw"])
        s = proxy_url_for_requests() or ""
        check("the httpx url embeds the credentials",
              s.startswith("http://") and REAL["user"] in s and REAL["pw"] in s,
              "rss_spider dropped these entirely before — an authenticating pool would 407")

    print("\n-- switched OFF is silent, not loud --")
    with proxy_env(enabled=False, **REAL):
        check("a disabled pool arms nothing", _proxy_configured() is False)
        check("...and the endpoint itself still reads as fine",
              _proxy_unusable_reason() is None,
              "so preflight can validate a pool BEFORE it is enabled")

    print("\n-- tier 3 is opt-in, because it is metered --")
    sig = inspect.signature(stealth_fetch)
    check("stealth_fetch defaults allow_proxy to False",
          sig.parameters["allow_proxy"].default is False,
          "it is called once per ARTICLE too; an always-on tier 3 bills the whole platform")

    ls = (_ROOT / "crawler/spiders/listing_spider.py").read_text(encoding="utf-8")
    check("the listing spider passes the per-source opt-in",
          "allow_proxy=wants_proxy" in ls and "requires_proxy" in ls)
    check("both listing fetches honour it (the first AND the rendered retry)",
          ls.count("allow_proxy=wants_proxy") == 2,
          f"{ls.count('allow_proxy=wants_proxy')} call(s)")

    rs_path = _ROOT / "crawler/spiders/rss_spider.py"
    rs = rs_path.read_text(encoding="utf-8")
    check("rss_spider resolves its proxy through the shared validator",
          "proxy_url_for_requests()" in rs and not reads_setting(rs_path, "proxy_pool_url"),
          "it used to read the raw setting, so the placeholder would have flowed through")
    check("rss_spider reports proxy_used from what it GOT, not what it intended",
          "counts[\"proxy_used\"] = proxies is not None" in rs,
          "it used to set the flag before the fetch, reporting a proxy never reached")

    pm_path = _ROOT / "crawler/middleware/proxy_middleware.py"
    pm = pm_path.read_text(encoding="utf-8")
    check("ProxyMiddleware resolves through the shared validator too",
          "proxy_settings_dict()" in pm and not reads_setting(pm_path, "proxy_pool_url"),
          "all three proxy paths now agree on what 'configured' means")
    check("no proxy path reads the raw setting any more",
          not any(reads_setting(_ROOT / p, "proxy_pool_url") for p in (
              "crawler/spiders/rss_spider.py",
              "crawler/spiders/listing_spider.py",
              "crawler/middleware/proxy_middleware.py")),
          "stealth_fetcher is the single place that decides what 'configured' means")

    print("\n-- the preflight can be run BEFORE enabling, and gates on real evidence --")
    pf = _ROOT / "scripts/preflight_proxy_pool.py"
    check("the preflight script exists", pf.exists())
    if pf.exists():
        src = pf.read_text(encoding="utf-8")
        tree = ast.parse(src)
        check("it accepts credentials on the command line",
              all(f"--{f}" in src for f in ("url", "username", "password")),
              "so a trial account is testable without editing .env")
        check("it never requires the flag to be on",
              "proxy_pool_enabled" not in src,
              "the point is to validate BEFORE enabling")
        check("it tests against sources that are actually blocked today",
              "blocked=True" in src and "source_crawl_runs" in src,
              "a pool must be judged on the pages it is bought to reach")
        check("it fails when the pool beats nothing",
              "return 1" in src and "beat NOTHING" in src,
              "connecting is not the same as working")
        check("it writes nothing",
              not any(w in src for w in ("UPDATE ", "INSERT ", "db.commit()")))
        check("it reports projected cost from measured bytes", "monthly_gb" in src)
        check("it is syntactically valid", isinstance(tree, ast.Module))

    print(f"\n{'FAILED: ' + '; '.join(FAILURES) if FAILURES else 'a placeholder can no longer masquerade as a proxy'}")
    return 1 if FAILURES else 0


if __name__ == "__main__":
    sys.exit(main())

"""Prove a residential proxy pool works BEFORE anyone switches it on.

Tier 3 of `crawler/stealth_fetcher.py` routes the stealth browser through a residential proxy
pool. It has never run: 0 of 790,082 crawl runs in 30 days used a proxy, because production has
been carrying the shipped template all along —

    PROXY_POOL_URL=http://proxy-provider:port
    PROXY_USERNAME=your_proxy_user
    PROXY_PASSWORD=your_proxy_pass

— and every gate in the codebase tested that string for *truthiness*, which it passes. So "is the
proxy configured?" answered yes for months while there was no provider at all.

This script exists so that never decides itself again. It answers three questions with evidence:

1. **Is the endpoint real?** Shape, DNS, TCP — before a single page is fetched.
2. **Does it actually beat the blocks?** It re-fetches sources that are genuinely bot-blocked
   today and reports which ones come back with real content. A pool that connects but still gets
   403'd is worth nothing, and that is a common outcome for cheap datacenter "residential" pools.
3. **What will it cost?** Residential bandwidth is billed per GB. It measures bytes actually
   transferred and extrapolates from the real crawl volume, so the monthly bill is a measurement
   rather than a guess.

Nothing is written and no setting is changed. It deliberately does NOT require
``PROXY_POOL_ENABLED=true`` — the entire point is to validate a trial account before enabling
anything, so credentials can be passed on the command line instead of edited into ``.env``.

    python scripts/preflight_proxy_pool.py --url http://gate.provider.com:7000 \
        --username USER --password PASS
    python scripts/preflight_proxy_pool.py                 # use whatever .env already has

Exit code is 0 only when the pool is usable AND beat at least one live block, so it can gate a
deploy step.
"""
from __future__ import annotations

import argparse
import socket
import sys
from pathlib import Path
from urllib.parse import urlparse

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import text  # noqa: E402

from app.config import settings  # noqa: E402
from app.database import SessionLocal  # noqa: E402
from crawler.stealth_fetcher import (  # noqa: E402
    _PLACEHOLDER_CREDS,
    _PLACEHOLDER_HOSTS,
    _browser_fetch,
)

#: A page that is not bot-hostile, used to separate "the proxy is broken" from "the site blocks
#: us anyway". If the control fails, nothing downstream means anything.
_CONTROL_URL = "https://example.com/"

#: Residential pools are quoted per GB. Anything above this is worth a second look before
#: enabling platform-wide.
_COST_WARN_GB = 5.0


def _shape_problem(url: str, user: str, pw: str) -> str | None:
    """Reject a placeholder before spending a single packet on it."""
    if not url:
        return "no proxy URL given (--url, or PROXY_POOL_URL in .env)"
    parsed = urlparse(url if "://" in url else f"http://{url}")
    host = (parsed.hostname or "").lower()
    if not host:
        return f"no host in {url!r}"
    if host in _PLACEHOLDER_HOSTS:
        return f"host {host!r} is the shipped placeholder — no pool has been purchased"
    try:
        if parsed.port is None:
            return f"no port in {url!r}"
    except ValueError:
        return f"port is not a number in {url!r} — this is still the template"
    if user.strip().lower() in _PLACEHOLDER_CREDS:
        return "PROXY_USERNAME is the shipped placeholder value"
    if pw.strip().lower() in _PLACEHOLDER_CREDS:
        return "PROXY_PASSWORD is the shipped placeholder value"
    return None


def _blocked_sources(limit: int) -> list[tuple[str, str]]:
    """(name, url) for sources that are bot-blocked and have NEVER succeeded.

    These are the only honest test targets: a pool must be judged on the pages it is being bought
    to reach, not on a page we can already fetch for free.
    """
    with SessionLocal() as db:
        return [
            (r[0] or "", r[1])
            for r in db.execute(text("""
                WITH r AS (
                    SELECT source_id,
                           count(*) FILTER (WHERE status = 'success') AS ok,
                           max(error) AS err
                    FROM source_crawl_runs
                    WHERE started_at > now() - interval '30 days'
                    GROUP BY source_id
                )
                SELECT s.name, s.url
                FROM r JOIN sources s ON s.id = r.source_id
                WHERE r.ok = 0 AND r.err LIKE '%blocked=True%'
                ORDER BY s.name
                LIMIT :lim
            """), {"lim": limit})
        ]


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--url", default=settings.proxy_pool_url or "")
    ap.add_argument("--username", default=settings.proxy_username or "")
    ap.add_argument("--password", default=settings.proxy_password or "")
    ap.add_argument("--samples", type=int, default=4,
                    help="how many blocked sources to test (default 4; each is a browser launch)")
    args = ap.parse_args()

    url, user, pw = args.url.strip(), args.username.strip(), args.password.strip()
    print("\npreflight_proxy_pool — nothing is written, no setting is changed\n")

    # ---- 1. shape -------------------------------------------------------------------------
    problem = _shape_problem(url, user, pw)
    if problem:
        print(f"  [FAIL] {problem}")
        print("\n  There is nothing to preflight. Buy a residential pool, then re-run with")
        print("  --url/--username/--password before touching PROXY_POOL_ENABLED.\n")
        return 1
    parsed = urlparse(url if "://" in url else f"http://{url}")
    host, port = parsed.hostname or "", parsed.port or 80
    print(f"  [ ok ] endpoint shape is real (host set, port {port}, credentials non-template)")

    # ---- 2. reachability ------------------------------------------------------------------
    try:
        socket.gethostbyname(host)
    except OSError as exc:
        print(f"  [FAIL] DNS does not resolve {host!r}: {type(exc).__name__}")
        return 1
    sock = socket.socket()
    sock.settimeout(10)
    try:
        sock.connect((host, port))
        print(f"  [ ok ] TCP connect to the pool succeeded")
    except OSError as exc:
        print(f"  [FAIL] cannot connect to the pool: {type(exc).__name__}: {exc}")
        return 1
    finally:
        sock.close()

    proxy = {"server": url}
    if user:
        proxy["username"], proxy["password"] = user, pw

    # ---- 3. control -----------------------------------------------------------------------
    print("\n  -- control fetch through the proxy (a site that does not block us) --")
    control = _browser_fetch(_CONTROL_URL, solve_cloudflare=False, proxy=proxy)
    if not control.ok:
        print(f"  [FAIL] even {_CONTROL_URL} failed through the proxy "
              f"(status={control.status}, error={control.error}).")
        print("         The pool itself is broken — no point testing blocked sites.\n")
        return 1
    print(f"  [ ok ] control page fetched through the proxy ({len(control.html):,} bytes)")

    # ---- 4. does it beat real blocks? -----------------------------------------------------
    targets = _blocked_sources(args.samples)
    if not targets:
        print("\n  [warn] no bot-blocked sources found to test against — cannot prove value.")
        print("         Treating that as a FAIL: do not enable a metered pool on faith.\n")
        return 1

    print(f"\n  -- {len(targets)} source(s) that are blocked today, re-fetched through the pool --")
    beat, total_bytes = 0, len(control.html)
    for name, turl in targets:
        res = _browser_fetch(turl, solve_cloudflare=True, proxy=proxy)
        total_bytes += len(res.html or "")
        verdict = "BEAT THE BLOCK" if res.ok else f"still blocked (status={res.status})"
        if res.ok:
            beat += 1
        print(f"    [{'PASS' if res.ok else 'fail'}] {name[:38]:<40} {verdict}")

    # ---- 5. cost --------------------------------------------------------------------------
    print("\n  -- projected cost, from the bytes actually transferred --")
    per_fetch = total_bytes / max(1, len(targets) + 1)
    # 407 blocked attempts a month is the measured volume for the 28 never-succeeding sources.
    monthly_gb = (per_fetch * 407) / 1_000_000_000
    print(f"    mean bytes per proxied page : {per_fetch:,.0f}")
    print(f"    at the measured 407 blocked attempts/month: ~{monthly_gb:.3f} GB")
    print(f"    (multiply by your provider's per-GB rate; {_COST_WARN_GB} GB is the review line)")
    print("    NOTE: this covers the 28 opted-in sources only, because tier 3 is opt-in per")
    print("          source. Marking more sources requires_proxy scales this linearly.")

    ok = beat > 0
    print(f"\n  {beat} of {len(targets)} live blocks were beaten.")
    if ok:
        print("  VERDICT: the pool works. Enabling PROXY_POOL_ENABLED=true is justified.\n")
    else:
        print("  VERDICT: the pool connects but beat NOTHING. Do not enable it — you would pay")
        print("           for bandwidth and still not see these publishers.\n")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())

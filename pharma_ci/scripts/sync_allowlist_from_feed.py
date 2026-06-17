"""Add a feed's source domains to the global trusted-source allowlist.

When the allowlist is ENABLED, ingestion keeps only articles whose URL host or
publisher name matches a pattern (``app/models/source_allowlist.py``) — so a newly
onboarded indication's articles are dropped *before* enrichment unless its
publishers are allow-listed. This script closes that gap data-drivenly: it reads
the registrable domains of the feed's own (enabled) sources and appends any that
aren't already covered. Nothing is hardcoded — the domain list is derived from the
sources the analyst curated.

Idempotent: a domain already covered by an existing pattern is skipped. The
allowlist's ``enabled`` flag is never changed. If the allowlist is currently
disabled this is a harmless no-op-for-behaviour (it still records the domains so
they're covered whenever it's turned on).

Run with:  python scripts/sync_allowlist_from_feed.py BC_HRP
"""
from __future__ import annotations

import sys
from pathlib import Path
from urllib.parse import urlparse

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import text  # noqa: E402

from app.database import SessionLocal  # noqa: E402
from app.models.source_allowlist import SourceAllowlist  # noqa: E402

# Second-level labels that are part of a multi-part public suffix (so we keep
# three labels, e.g. nice.org.uk, company.com.cn) rather than two (org.uk).
_MULTI_TLD_SLD = {"co", "com", "org", "net", "gov", "ac", "go", "edu"}


def registrable_domain(host: str) -> str:
    """Best-effort registrable domain so subdomains are covered by one pattern
    (ir.pfizer.com & investor.pfizer.com -> pfizer.com; www.nice.org.uk -> nice.org.uk)."""
    host = (host or "").strip().lower().strip(".")
    if host.startswith("www."):
        host = host[4:]
    labels = host.split(".")
    if len(labels) <= 2:
        return host
    if labels[-2] in _MULTI_TLD_SLD and len(labels) >= 3:
        return ".".join(labels[-3:])
    return ".".join(labels[-2:])


def sync(feed_key: str) -> int:
    feed_key = (feed_key or "").strip().upper()
    if not feed_key:
        print("sync_allowlist_from_feed: a feed_key is required.")
        return 2

    with SessionLocal() as db:
        urls = db.execute(
            text(
                "SELECT s.url FROM sources s "
                "JOIN source_feeds sf ON sf.source_id = s.id "
                "WHERE sf.feed_key = :fk AND sf.enabled = true"
            ),
            {"fk": feed_key},
        ).scalars().all()

        if not urls:
            print(f"sync_allowlist_from_feed: no enabled sources for feed {feed_key}.")
            return 0

        domains = sorted({
            d for u in urls
            if (d := registrable_domain(urlparse(u).hostname or ""))
        })

        row = db.get(SourceAllowlist, 1)
        if row is None:
            row = SourceAllowlist(id=1, enabled=True, patterns=[])
            db.add(row)
        existing = [str(p).strip().lower() for p in (row.patterns or []) if str(p).strip()]

        added: list[str] = []
        for dom in domains:
            # Covered already if any existing pattern is a substring of this domain
            # (mirrors the runtime match: pattern-in-host).
            if any(p in dom for p in existing):
                continue
            added.append(dom)
            existing.append(dom)

        if added:
            # Reassign (not mutate) so SQLAlchemy flags the JSONB column dirty.
            row.patterns = list(row.patterns or []) + added
            db.commit()

    print(
        f"sync_allowlist_from_feed: feed {feed_key} — {len(domains)} domain(s) seen, "
        f"added {len(added)} new pattern(s)"
        + (f": {', '.join(added)}" if added else " (all already covered).")
    )
    return 0


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("usage: python scripts/sync_allowlist_from_feed.py <FEED_KEY>")
        raise SystemExit(2)
    raise SystemExit(sync(sys.argv[1]))

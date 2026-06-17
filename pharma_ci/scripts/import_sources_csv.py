"""Bulk-import listing-page sources from a CSV — for loading your real URL list.

The multi-step monitor crawls every active ``scrapy`` source every ~30 min. This
script lets you load hundreds/thousands of company news / PR pages at once instead
of adding them one-by-one in the UI.

CSV columns (header row required; only ``url`` is mandatory):

    url               (required) the listing / press-release page to monitor
    name              (optional) display name; defaults to the URL host
    feed_key          (optional) the indication this source feeds — validated
                      against the live therapy-area registry (MASH, AUD, ALD,
                      BC_HRP, …). An unknown/unregistered key is reported and the
                      row is loaded UNSCOPED rather than silently mis-bound.
    source_type       (optional) company | investor | regulator | news | clinical
    trust_score       (optional) 1-10; defaults to 7
    crawl_batch_group (optional) staggers crawl dispatch; defaults to "imported"
    force_browser     (optional) true/false — force the JS browser for this listing
    recency_hours     (optional) look-back window; defaults to 72 (3 days)

Scoping is written to BOTH planes so the source is monitored AND routes correctly:
  * ``therapy_areas[]`` + ``scrapegraph_config.feed_key`` — the legacy 1:1 plane.
  * a ``source_feeds`` row ``(source_id, feed_key)`` — the AUTHORITATIVE N:M plane
    the listing spider reads first (``listing_spider._feed_keys_for_source``). Without
    it a non-MASH/AUD/ALD source would fall back to the legacy KNOWN_FEEDS gate and
    its articles would not route to the feed.

Nothing here is indication-hardcoded: valid feeds come from ``app.indications``
(the registry), so a newly onboarded indication works with no code change.

Idempotent: a URL already in the table is skipped (but its ``source_feeds`` link is
still ensured), so re-running only adds what's missing.

Run with:  python scripts/import_sources_csv.py [path/to/sources.csv]
           (defaults to scripts/sources.csv)
"""
from __future__ import annotations

import csv
import sys
from pathlib import Path
from urllib.parse import urlparse

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import select  # noqa: E402

from app.database import SessionLocal  # noqa: E402
from app.indications import get_enabled_keys  # noqa: E402
from app.models.source import (  # noqa: E402
    ScrapingMethod,
    Source,
    SourceStatus,
    SourceType,
)
from app.models.source_feed import SourceFeed  # noqa: E402


def _truthy(value: str | None) -> bool:
    return (value or "").strip().lower() in {"1", "true", "yes", "y", "on"}


def _ensure_source_feed(db, source_id, feed_key: str) -> int:
    """Idempotently link a source to a feed in the authoritative N:M plane.

    Returns 1 if a new ``source_feeds`` row was added, else 0. No plane lock — this
    is source CONFIG (see app/models/source_feed.py), not a fleet membership plane."""
    exists = db.execute(
        select(SourceFeed.id).where(
            SourceFeed.source_id == source_id, SourceFeed.feed_key == feed_key
        ).limit(1)
    ).scalar_one_or_none()
    if exists is not None:
        return 0
    db.add(SourceFeed(source_id=source_id, feed_key=feed_key, enabled=True))
    return 1


def import_csv(path: Path) -> None:
    """Insert one source per CSV row whose URL isn't already present."""
    if not path.exists():
        print(f"import_sources_csv: file not found: {path}")
        return

    inserted = skipped = bad = linked = 0
    unknown_feeds: dict[str, int] = {}
    with path.open(newline="", encoding="utf-8-sig") as fh, SessionLocal() as db:
        # Valid feeds = the live registry, NOT a hardcoded set. A row whose
        # feed_key is not a registered indication is loaded unscoped + reported.
        valid_feeds = {k.upper() for k in get_enabled_keys(db)}

        for row in csv.DictReader(fh):
            url = (row.get("url") or "").strip()
            if not url.startswith("http"):
                bad += 1
                continue

            raw_feed = (row.get("feed_key") or "").strip().upper()
            if raw_feed and raw_feed not in valid_feeds:
                unknown_feeds[raw_feed] = unknown_feeds.get(raw_feed, 0) + 1
            feed_key = raw_feed if raw_feed in valid_feeds else None

            existing = db.execute(
                select(Source.id).where(Source.url == url).limit(1)
            ).scalar_one_or_none()
            if existing is not None:
                skipped += 1
                if feed_key:
                    linked += _ensure_source_feed(db, existing, feed_key)
                continue

            stype_raw = (row.get("source_type") or "company").strip().lower()
            try:
                stype = SourceType(stype_raw)
            except ValueError:
                stype = SourceType.company
            try:
                trust = int(row.get("trust_score") or 7)
            except ValueError:
                trust = 7

            config: dict = {"mode": "auto"}
            if feed_key:
                config["feed_key"] = feed_key
            config["recency_hours"] = int(row.get("recency_hours") or 72)
            if _truthy(row.get("force_browser")):
                config["force_browser"] = True

            source = Source(
                name=(row.get("name") or "").strip()
                or urlparse(url).hostname
                or url,
                url=url,
                source_type=stype,
                scraping_method=ScrapingMethod.scrapy,
                status=SourceStatus.active,
                trust_score=max(1, min(trust, 10)),
                therapy_areas=[feed_key] if feed_key else None,
                crawl_frequency_minutes=30,
                rate_limit_per_minute=6,
                respect_robots_txt=True,
                crawl_batch_group=(row.get("crawl_batch_group") or "").strip() or "imported",
                scrapegraph_config=config,
            )
            db.add(source)
            db.flush()   # assign source.id so we can write the source_feeds link
            inserted += 1
            if feed_key:
                linked += _ensure_source_feed(db, source.id, feed_key)
        db.commit()

    print(
        f"import_sources_csv: inserted {inserted}, linked {linked} source_feeds, "
        f"skipped {skipped} existing, {bad} rows with a bad/missing URL."
    )
    if unknown_feeds:
        detail = ", ".join(f"{k}×{n}" for k, n in sorted(unknown_feeds.items()))
        print(
            f"  WARNING: {sum(unknown_feeds.values())} row(s) named a feed not in the "
            f"registry ({detail}) — loaded UNSCOPED. Register the indication first "
            f"(scripts/register_indication.py) or fix the feed_key, then re-run."
        )


if __name__ == "__main__":
    target = Path(sys.argv[1]) if len(sys.argv) > 1 else (
        Path(__file__).resolve().parent / "sources.csv"
    )
    import_csv(target)

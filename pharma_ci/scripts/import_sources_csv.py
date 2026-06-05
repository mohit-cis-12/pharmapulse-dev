"""Bulk-import listing-page sources from a CSV — for loading your real URL list.

The multi-step monitor crawls every active ``scrapy`` source every ~30 min. This
script lets you load hundreds/thousands of company news / PR pages at once instead
of adding them one-by-one in the UI.

CSV columns (header row required; only ``url`` is mandatory):

    url            (required) the listing / press-release page to monitor
    name           (optional) display name; defaults to the URL host
    feed_key       (optional) MASH | AUD | ALD — which News-UI feed it feeds
    source_type    (optional) company | investor | regulator | news | clinical
    trust_score    (optional) 1-10; defaults to 7
    force_browser  (optional) true/false — force the JS browser for this listing
    recency_hours  (optional) look-back window; defaults to 72 (3 days)

Idempotent: a URL already in the table is skipped, so re-running only adds new rows.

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
from app.models.source import (  # noqa: E402
    ScrapingMethod,
    Source,
    SourceStatus,
    SourceType,
)

KNOWN_FEEDS = {"MASH", "AUD", "ALD"}


def _truthy(value: str | None) -> bool:
    return (value or "").strip().lower() in {"1", "true", "yes", "y", "on"}


def import_csv(path: Path) -> None:
    """Insert one source per CSV row whose URL isn't already present."""
    if not path.exists():
        print(f"import_sources_csv: file not found: {path}")
        return

    inserted = skipped = bad = 0
    with path.open(newline="", encoding="utf-8-sig") as fh, SessionLocal() as db:
        for row in csv.DictReader(fh):
            url = (row.get("url") or "").strip()
            if not url.startswith("http"):
                bad += 1
                continue
            if db.execute(
                select(Source.id).where(Source.url == url).limit(1)
            ).scalar_one_or_none() is not None:
                skipped += 1
                continue

            feed_key = (row.get("feed_key") or "").strip().upper()
            stype_raw = (row.get("source_type") or "company").strip().lower()
            try:
                stype = SourceType(stype_raw)
            except ValueError:
                stype = SourceType.company
            try:
                trust = int(row.get("trust_score") or 7)
            except ValueError:
                trust = 7

            config = {"mode": "auto"}
            if feed_key in KNOWN_FEEDS:
                config["feed_key"] = feed_key
            config["recency_hours"] = int(row.get("recency_hours") or 72)
            if _truthy(row.get("force_browser")):
                config["force_browser"] = True

            db.add(
                Source(
                    name=(row.get("name") or "").strip()
                    or urlparse(url).hostname
                    or url,
                    url=url,
                    source_type=stype,
                    scraping_method=ScrapingMethod.scrapy,
                    status=SourceStatus.active,
                    trust_score=max(1, min(trust, 10)),
                    therapy_areas=[feed_key] if feed_key in KNOWN_FEEDS else None,
                    crawl_frequency_minutes=30,
                    rate_limit_per_minute=6,
                    respect_robots_txt=True,
                    crawl_batch_group="imported",
                    scrapegraph_config=config,
                )
            )
            inserted += 1
        db.commit()

    print(
        f"import_sources_csv: inserted {inserted}, skipped {skipped} existing, "
        f"{bad} rows with a bad/missing URL."
    )


if __name__ == "__main__":
    target = Path(sys.argv[1]) if len(sys.argv) > 1 else (
        Path(__file__).resolve().parent / "sources.csv"
    )
    import_csv(target)

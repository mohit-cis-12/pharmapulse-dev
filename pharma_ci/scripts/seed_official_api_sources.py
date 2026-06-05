"""Seed high-trust official-API sources: openFDA (recalls) + SEC EDGAR (8-K).

These route through the listing crawl's API branches (crawler.openfda /
crawler.sec_edgar), so they need no scraping. Idempotent: skipped if the URL
already exists. scraping_method='scrapy' so dispatch_listing_sources picks them up.

Run with:  python scripts/seed_official_api_sources.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.database import SessionLocal  # noqa: E402
from app.models.source import ScrapingMethod, Source, SourceStatus, SourceType  # noqa: E402

SOURCES = [
    {
        "name": "openFDA — Drug Recalls/Enforcement",
        "url": "https://api.fda.gov/drug/enforcement.json",
        "source_type": SourceType.regulator,
        "trust": 10,
        "feed": "MASH",
        "recency_hours": 336,
    },
    {
        "name": "SEC EDGAR — 8-K (MASH)",
        "url": "https://efts.sec.gov/LATEST/search-index?q=%22MASH%22&forms=8-K",
        "source_type": SourceType.investor,
        "trust": 8,
        "feed": "MASH",
        "recency_hours": 336,
    },
    {
        "name": "SEC EDGAR — 8-K (resmetirom)",
        "url": "https://efts.sec.gov/LATEST/search-index?q=resmetirom&forms=8-K",
        "source_type": SourceType.investor,
        "trust": 8,
        "feed": "MASH",
        "recency_hours": 336,
    },
]


def seed() -> None:
    added = 0
    with SessionLocal() as db:
        for s in SOURCES:
            exists = db.query(Source).filter(Source.url == s["url"]).first()
            if exists is not None:
                continue
            db.add(Source(
                name=s["name"],
                url=s["url"],
                source_type=s["source_type"],
                scraping_method=ScrapingMethod.scrapy,
                status=SourceStatus.active,
                trust_score=s["trust"],
                crawl_frequency_minutes=720,
                scrapegraph_config={"feed_key": s["feed"], "recency_hours": s["recency_hours"]},
            ))
            added += 1
        db.commit()
    print(f"seed_official_api_sources: added {added} source(s) (rest already present).")


if __name__ == "__main__":
    seed()

"""Seed a curated starter set of listing-page sources for the multi-step monitor.

These are company news / press-release *listing pages* (not RSS feeds) that the
``dispatch_listing_sources`` task crawls every ~30 min via the stealth listing
crawl. The starter set is MASH-heavy because that's where the dedicated company
newsrooms are; AUD / ALD continue to be covered by the Google News RSS feeds.

Idempotent: a source is inserted only if its URL isn't already present, so a
user who has edited the Source Manager is never overwritten.

NOTE: newsroom URLs drift. If a source shows up "degraded" in the Source
Manager, open it and correct the URL — the crawler does the rest.

Run with:  python scripts/seed_listing_sources.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import select  # noqa: E402

from app.database import SessionLocal  # noqa: E402
from app.models.source import (  # noqa: E402
    ScrapingMethod,
    Source,
    SourceStatus,
    SourceType,
)

# (name, url, source_type, trust_score, therapy_area, config-overrides)
# scraping_method is "scrapy" for all — the stealth fetcher auto-escalates to a
# real browser when a site blocks the cheap HTTP tier, so we don't need to label
# JS sites up front. Set ``force_browser: True`` in the override only when a
# source is known to require JS rendering even for its listing page.
_SOURCES: list[tuple[str, str, SourceType, int, str, dict]] = [
    ("Madrigal Pharmaceuticals — News", "https://www.madrigalpharma.com/news/", SourceType.company, 9, "MASH", {}),
    ("Akero Therapeutics — News", "https://ir.akerotx.com/news-releases", SourceType.investor, 9, "MASH", {}),
    ("89bio — Press Releases", "https://www.89bio.com/news-events/press-releases/", SourceType.company, 9, "MASH", {}),
    ("Viking Therapeutics — News", "https://ir.vikingtherapeutics.com/news-releases", SourceType.investor, 9, "MASH", {}),
    ("Inventiva — Press Releases", "https://inventivapharma.com/category/press-releases/", SourceType.company, 9, "MASH", {}),
    ("GENFIT — Press Releases", "https://www.genfit.com/press-room/press-releases/", SourceType.company, 9, "MASH", {}),
    ("Sagimet Biosciences — News", "https://ir.sagimet.com/news-releases", SourceType.investor, 8, "MASH", {}),
    ("Galectin Therapeutics — Press Releases", "https://galectintherapeutics.com/news/press-releases/", SourceType.company, 8, "MASH", {}),
    ("Altimmune — News", "https://ir.altimmune.com/news-releases", SourceType.investor, 8, "MASH", {}),
    ("Zealand Pharma — News", "https://www.zealandpharma.com/news", SourceType.company, 8, "MASH", {}),
    ("Novo Nordisk — Latest News", "https://www.novonordisk.com/news-and-media/news-and-ir-materials.html", SourceType.company, 9, "MASH", {}),
    ("Eli Lilly — News Releases", "https://investor.lilly.com/news-releases", SourceType.investor, 9, "MASH", {}),
    ("Boehringer Ingelheim — Press", "https://www.boehringer-ingelheim.com/press-release-overview", SourceType.company, 8, "MASH", {}),
    ("Corcept Therapeutics — News", "https://ir.corcept.com/news-releases", SourceType.investor, 7, "MASH", {}),
    ("Sagimet — backup newsroom", "https://www.sagimet.com/news", SourceType.company, 7, "MASH", {}),
    ("Aligos Therapeutics — News", "https://ir.aligos.com/news-releases", SourceType.investor, 8, "MASH", {}),
    ("Eccogene — News", "https://www.eccogene.com/news", SourceType.company, 7, "MASH", {}),
    ("Sciwind Biosciences — News", "https://www.sciwindbio.com/en/news", SourceType.company, 7, "MASH", {}),
    ("Roche — Media Releases", "https://www.roche.com/media/releases", SourceType.company, 9, "MASH", {}),
    ("Regeneron — Newsroom", "https://newsroom.regeneron.com/", SourceType.company, 8, "MASH", {}),
]


def seed() -> None:
    """Insert any starter source whose URL isn't already in the table."""
    inserted = 0
    with SessionLocal() as db:
        for name, url, stype, trust, area, override in _SOURCES:
            exists = db.execute(
                select(Source.id).where(Source.url == url).limit(1)
            ).scalar_one_or_none()
            if exists is not None:
                continue
            config = {"mode": "auto", "feed_key": area, "recency_hours": 72}
            config.update(override)
            db.add(
                Source(
                    name=name,
                    url=url,
                    source_type=stype,
                    scraping_method=ScrapingMethod.scrapy,
                    status=SourceStatus.active,
                    trust_score=trust,
                    therapy_areas=[area],
                    crawl_frequency_minutes=30,
                    rate_limit_per_minute=6,
                    respect_robots_txt=True,
                    crawl_batch_group="mash_ir",
                    scrapegraph_config=config,
                )
            )
            inserted += 1
        db.commit()
    print(f"seed_listing_sources: inserted {inserted} new source(s).")


if __name__ == "__main__":
    seed()

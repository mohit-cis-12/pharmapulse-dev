"""P4-A3 acceptance — the listing/RSS crawl dispatchers stay SOURCE-driven, never per-indication.

P2's "one crawl → many indications" must never regress into per-indication crawls (which would
multiply crawl load 3,000×). This asserts the invariant behaviorally: dispatch_listing_sources /
dispatch_rss_sources fan out over active Source rows of the right scraping_method, their dispatched
count scales 1:1 with added Sources, and adding therapy_areas does NOT change it. crawl_source's
enqueue is monkeypatched (no broker / no real crawl).

    docker compose -p pharmaci_staging run --rm --no-deps api python tests/test_crawl_dispatch_source_driven.py
"""
from __future__ import annotations

import sys

from sqlalchemy import text

from app.database import SessionLocal
from app.models.source import ScrapingMethod, Source, SourceStatus, SourceType
from app.models.therapy_area import TherapyArea
from workers import crawl_tasks
from workers.crawl_tasks import dispatch_listing_sources, dispatch_rss_sources

FAILURES: list[str] = []
_PREFIX = "zzsrc-"


def check(name: str, cond: bool, detail: str = "") -> None:
    print(f"  [{'PASS' if cond else 'FAIL'}] {name}" + (f"  ({detail})" if detail else ""))
    if not cond:
        FAILURES.append(name)


def _src(n: int, method: ScrapingMethod) -> Source:
    return Source(name=f"{_PREFIX}{method.value}-{n}", url=f"https://{_PREFIX}{method.value}-{n}.example.com",
                  source_type=SourceType.news, scraping_method=method, status=SourceStatus.active,
                  trust_score=50)


def main() -> int:
    orig = crawl_tasks.crawl_source.apply_async
    crawl_tasks.crawl_source.apply_async = lambda *a, **k: None  # swallow the enqueue
    db = SessionLocal()
    try:
        base_listing = dispatch_listing_sources()["dispatched"]
        base_rss = dispatch_rss_sources()["dispatched"]

        for i in range(3):
            db.add(_src(i, ScrapingMethod.scrapy))
        for i in range(2):
            db.add(_src(i, ScrapingMethod.rss))
        db.commit()

        check("listing dispatch scales 1:1 with added scrapy/playwright Sources (+3)",
              dispatch_listing_sources()["dispatched"] - base_listing == 3, "")
        check("rss dispatch scales 1:1 with added rss Sources (+2)",
              dispatch_rss_sources()["dispatched"] - base_rss == 2, "")

        # adding indications must NOT change the candidate count (source-driven, not per-indication)
        after_listing = dispatch_listing_sources()["dispatched"]
        for i in range(5):
            db.add(TherapyArea(key=f"ZZA3{i}", label=f"zz a3 {i}", position=970 + i,
                               enabled=True, activity_tier="hot"))
        db.commit()
        check("adding 5 therapy_areas does NOT change listing dispatch count",
              dispatch_listing_sources()["dispatched"] == after_listing,
              f"{dispatch_listing_sources()['dispatched']} vs {after_listing}")
    finally:
        crawl_tasks.crawl_source.apply_async = orig
        db.rollback()
        db.execute(text("DELETE FROM sources WHERE name LIKE :p"), {"p": f"{_PREFIX}%"})
        db.execute(text("DELETE FROM therapy_areas WHERE key LIKE 'ZZA3%'"))
        db.commit()
        db.close()

    print()
    if FAILURES:
        print(f"RESULT: FAIL ({len(FAILURES)} failing): {', '.join(FAILURES)}")
        return 1
    print("RESULT: PASS — listing/RSS dispatchers are source-driven (count scales with Source rows, "
          "invariant to therapy_areas count) (P4-A3)")
    return 0


if __name__ == "__main__":
    sys.exit(main())

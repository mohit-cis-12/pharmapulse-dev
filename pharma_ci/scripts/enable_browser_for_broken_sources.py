"""Enable browser rendering on JS-rendered company/IR listing sources.

Generic ``mode:auto`` scraping of a JavaScript-rendered listing page returns the
page's nav/boilerplate (menus, "Read More"/"Discover More" buttons), not the
actual press releases — so the source "succeeds" while ingesting only junk
(see app/monitoring.py ``extraction_broken``). ``run_listing_crawl`` only renders
a real browser when ``scrapegraph_config.force_browser`` is set, so this flips it
on for the company/investor sources that have produced articles but ZERO
``processed`` (boilerplate-only), and lengthens their crawl cadence so the
heavier browser crawls spread out (``dispatch_listing_sources`` now honours
``crawl_frequency_minutes``).

Idempotent — only touches sources not already on force_browser.

Run:  python scripts/enable_browser_for_broken_sources.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import text  # noqa: E402

from app.database import SessionLocal  # noqa: E402

# Browser crawls are ~15-30s each; run these on a slow cadence (4h) so they don't
# saturate the worker pool. Company/IR press releases are not second-sensitive.
BROWSER_CADENCE_MIN = 240


def run() -> None:
    with SessionLocal() as db:
        res = db.execute(
            text(
                """
                WITH broken AS (
                    SELECT a.source_id
                    FROM articles a
                    GROUP BY a.source_id
                    HAVING count(*) > 0
                       AND count(*) FILTER (WHERE a.status = 'processed') = 0
                )
                UPDATE sources s
                SET scrapegraph_config = COALESCE(scrapegraph_config, '{}'::jsonb)
                                         || '{"force_browser": true}'::jsonb,
                    crawl_frequency_minutes = :cadence
                WHERE s.scraping_method::text = 'scrapy'
                  AND s.status = 'active'
                  AND s.source_type::text IN ('company', 'investor')
                  AND s.id IN (SELECT source_id FROM broken)
                  AND COALESCE(s.scrapegraph_config->>'force_browser', 'false') <> 'true'
                """
            ),
            {"cadence": BROWSER_CADENCE_MIN},
        )
        db.commit()
        print(
            f"enable_browser_for_broken_sources: updated {res.rowcount} source(s) "
            f"(force_browser=true, cadence={BROWSER_CADENCE_MIN}min)."
        )


if __name__ == "__main__":
    run()

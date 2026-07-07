"""One-off + idempotent cleanup for the "old/undated news in the feed" fix.

Going-forward behaviour is fixed in code (listing_spider non-article filter + 24h default;
crawl_tasks verifies the article-page date + drops stale/undatable HTML items; enrich/feed
rank by the TRUE publish date). This script aligns EXISTING data with that:

1. Set ``scrapegraph_config.recency_hours = 24`` ("today's news") on every HTML-LISTING source
   (kind not in clinicaltrials/pubmed). CT.gov / PubMed query sources keep their wider window.
2. Undo the old ``event_date = scraped_at`` fallback for undated rows (so they rank by their
   true — absent — date and sink, instead of masquerading as fresh).
3. Hide the existing undated HTML-listing articles (status -> filtered_out): these are the
   historical IR/results entries the crawler couldn't date. ``filtered_out`` keeps the
   dedup hash (so a re-crawl won't re-ingest) and is reversible.

Read-safe + idempotent. Run:  python scripts/fix_feed_recency.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import text  # noqa: E402

from app.database import SessionLocal  # noqa: E402

_NEWS_24H = text(
    "UPDATE sources SET scrapegraph_config = "
    "  jsonb_set(coalesce(scrapegraph_config, '{}'::jsonb), '{recency_hours}', '24'::jsonb) "
    "WHERE coalesce(scrapegraph_config->>'kind', '') NOT IN ('clinicaltrials', 'pubmed')"
)
_BACKFILL_EVENT_DATE = text(
    "UPDATE articles SET event_date = NULL "
    "WHERE published_at IS NULL AND event_date IS NOT NULL AND event_date = scraped_at"
)
_HIDE_UNDATED_LISTING = text(
    "UPDATE articles a SET status = 'filtered_out' "
    "WHERE a.published_at IS NULL "
    "  AND a.status NOT IN ('filtered_out', 'duplicate') "
    "  AND a.source_id IS NOT NULL "
    # Trusted KOL publishers (OncLive et al.) carry evergreen, often-undated interview
    # content — never purge them for lacking a date. Keeps the manual cleanup idempotent
    # with the going-forward exemption in workers/crawl_tasks.py.
    "  AND (:trusted_re = '' OR (a.url !~* :trusted_re AND coalesce(a.publisher,'') !~* :trusted_re)) "
    "  AND EXISTS (SELECT 1 FROM sources s WHERE s.id = a.source_id "
    "              AND coalesce(s.scrapegraph_config->>'kind', '') NOT IN ('clinicaltrials', 'pubmed'))"
)


def run() -> int:
    import re as _re

    from app.config import settings as _settings

    # Regex alternation of trusted KOL publisher hosts (config-driven, not user input);
    # "" disables the exemption clause. Matched case-insensitively against url + publisher.
    _hosts = [_re.escape(h) for h in (_settings.trusted_kol_publishers or []) if h]
    trusted_re = ("(" + "|".join(_hosts) + ")") if _hosts else ""
    with SessionLocal() as db:
        n_src = db.execute(_NEWS_24H).rowcount or 0
        n_evt = db.execute(_BACKFILL_EVENT_DATE).rowcount or 0
        n_hid = db.execute(
            _HIDE_UNDATED_LISTING, {"trusted_re": trusted_re}
        ).rowcount or 0
        db.commit()
    print(f"fix_feed_recency: news/listing sources set to 24h = {n_src}; "
          f"event_date undated-fallback cleared = {n_evt}; "
          f"undated listing articles hidden (filtered_out) = {n_hid}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(run())

"""Rescue trusted-KOL-publisher (OncLive et al.) articles that were wrongly filtered_out.

Companion to the OncLive KOL-capture fixes (word-bounded content tagging, trusted-
publisher relevance bypass, recency exemption, semantic primary feed_key, CDATA/title
cleanup). Run this AFTER those are deployed so the re-enrich uses the fixed gates. It:

  1. Cleans corrupted titles IN PLACE (CDATA wrappers, leading rank badge, date prefix)
     via ``crawler.spiders.rss_spider.clean_title`` — so the relevance/dedup gates and the
     UI see the real headline.
  2. Re-enqueues every ``filtered_out`` trusted-publisher article through ``enrich_article``,
     so the fixed gates re-evaluate it: word-bounded tagging drops the substring cross-tags
     (e.g. the MASH tag that came from "Nashville"), ``promote_article_feeds`` reconciles
     membership and DELETES the dead ``content_scan`` rows, the trusted-publisher carve-out
     keeps the item out of the single-feed relevance hard-drop, ``feed_key`` is set from the
     SURFACING/subject feed (not min registry position), and ``status`` flips to ``processed``.
     Genuinely off-topic items simply get no ``is_content`` membership (invisible, harmless) —
     nothing is force-shown into a feed.

Read-only by default (prints what it WOULD do); pass ``--apply`` to write. Idempotent.

Run:  python scripts/backfill_onclive_kol.py            # dry-run
      python scripts/backfill_onclive_kol.py --apply    # clean titles + re-enqueue enrich
      python scripts/backfill_onclive_kol.py --apply --limit 20
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import func, or_, select  # noqa: E402

from app.config import settings  # noqa: E402
from app.database import SessionLocal  # noqa: E402
from app.materiality import is_trusted_kol_publisher  # noqa: E402
from app.models.article import Article, ArticleStatus  # noqa: E402
from crawler.spiders.rss_spider import clean_title  # noqa: E402

# Aggressive listing-title de-crusting, safe to apply ONLY to this curated trusted-publisher
# set (the general clean_title stays conservative for the RSS path). Strips a leading rank
# badge ("5 MANGROVE Trial…") and a scraped date label ("June 30, 2026 SERENA-6…") that the
# listing DOM concatenated onto the headline. Going forward these are avoided by refreshing
# the title from the clean article-page <title> in workers/crawl_tasks.py.
_LEAD_BADGE = re.compile(r"^\s*\d{1,3}\s+(?=[A-Za-z])")
_MONTHS = ("January|February|March|April|May|June|July|August|September|"
           "October|November|December")
_LEAD_DATE = re.compile(
    rf"^\s*(?:{_MONTHS})\s+\d{{1,2}}(?:st|nd|rd|th)?,?\s+\d{{4}}\s+", re.IGNORECASE
)


def _decrust(title: str | None) -> str:
    t = clean_title(title or "")          # CDATA + entities + {{templates}}
    t = _LEAD_DATE.sub("", t)             # "June 30, 2026 " prefix
    t = _LEAD_BADGE.sub("", t)            # "5 " rank badge
    return " ".join(t.split()).strip(" -–—|")


def run(apply: bool, limit: int | None) -> int:
    hosts = [h for h in (settings.trusted_kol_publishers or []) if h]
    if not hosts:
        print("no trusted_kol_publishers configured; nothing to do")
        return 0
    trusted_re = "(" + "|".join(re.escape(h) for h in hosts) + ")"

    cleaned = 0
    to_enrich: list[str] = []
    with SessionLocal() as db:
        q = (
            select(Article)
            .where(Article.status == ArticleStatus.filtered_out)
            .where(
                or_(
                    Article.url.op("~*")(trusted_re),
                    func.coalesce(Article.publisher, "").op("~*")(trusted_re),
                )
            )
            .order_by(Article.published_at.desc().nullslast())
        )
        if limit:
            q = q.limit(limit)
        rows = db.execute(q).scalars().all()

        for a in rows:
            # Authoritative per-row check (the SQL regex is only a prefilter).
            if not is_trusted_kol_publisher(a.url, a.publisher):
                continue
            new_t = _decrust(a.title)
            if new_t and new_t != "(untitled)" and new_t != (a.title or ""):
                cleaned += 1
                if apply:
                    a.title = new_t
            to_enrich.append(str(a.id))
        if apply:
            db.commit()

    # Re-enqueue enrichment AFTER the cleaned titles are committed, so the relevance gate
    # reads the real headline. enrich_article.delay hands each to the (redeployed) workers.
    if apply and to_enrich:
        from workers.enrich_tasks import enrich_article
        for aid in to_enrich:
            # force=True: these are filtered_out rows being deliberately rescued —
            # enrich_article now refuses to resurrect a drop unless asked.
            enrich_article.delay(aid, force=True)

    print(
        f"backfill_onclive_kol: matched={len(to_enrich)} filtered_out trusted-publisher "
        f"articles; titles_cleaned={cleaned}; "
        + (f"re-enqueued={len(to_enrich)} enrich tasks" if apply
           else "DRY-RUN (pass --apply to clean titles + re-enqueue)")
    )
    return 0


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--apply", action="store_true", help="write changes + enqueue enrich")
    ap.add_argument("--limit", type=int, default=None, help="cap rows processed")
    args = ap.parse_args()
    raise SystemExit(run(args.apply, args.limit))

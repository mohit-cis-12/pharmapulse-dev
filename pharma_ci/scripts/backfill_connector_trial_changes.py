"""Backfill: scrape CT.gov record history for every trial the NEWS FEED has
captured as a trial-update article, so each feed item can show its exact
version-to-version change.

The ongoing detector (``detect_trial_changes``) only covers FRESH captures (the
last few days). This one-shot pass covers the whole existing trial-update
backlog. It reads the distinct NCT ids from trial-update articles and runs the
change detector for each — idempotent (the ``(nct, field, version_to)`` unique
key means re-running creates no duplicate ``trial_changes``).

    docker compose exec api python scripts/backfill_connector_trial_changes.py
    docker compose exec api python scripts/backfill_connector_trial_changes.py --limit 50

Hits CT.gov's per-study history endpoint (~1-3 calls/trial), throttled.
"""
from __future__ import annotations

import argparse
import time

from sqlalchemy import select

from app.database import SessionLocal
from app.models.article import Article
from app.trial_change_feed import compute_changes_for_trial, extract_nct


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--limit", type=int, default=None,
                    help="cap on number of distinct trials (default: all captured)")
    ap.add_argument("--sleep", type=float, default=0.3,
                    help="seconds between trials (be polite to CT.gov)")
    args = ap.parse_args()

    with SessionLocal() as db:
        rows = db.execute(
            select(Article.url, Article.canonical_url, Article.feed_key)
            .where(Article.content_type == "trial_update")
            .order_by(Article.scraped_at.desc().nullslast())
        ).all()
        # distinct NCT -> the feed it was captured under (first seen)
        seen: dict[str, str | None] = {}
        for url, canon, feed_key in rows:
            nct = extract_nct(canon, url)
            if nct and nct not in seen:
                seen[nct] = feed_key
        items = list(seen.items())
        if args.limit:
            items = items[: args.limit]

        print(f"Scraping CT.gov history for {len(items)} captured trial(s)…", flush=True)
        total = 0
        changed = 0
        for i, (nct, feed_key) in enumerate(items, 1):
            n = compute_changes_for_trial(db, nct, indication=feed_key)
            total += n
            if n:
                changed += 1
                print(f"  [{i}/{len(items)}] {nct} ({feed_key}): +{n} change(s)", flush=True)
            time.sleep(args.sleep)
        print(
            f"Done. {changed}/{len(items)} captured trials had material history; "
            f"{total} new change row(s) written.",
            flush=True,
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

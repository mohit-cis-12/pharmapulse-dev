"""One-off historical news backfill via Google News date-windowed queries.

The regular ``fetch_feed`` task only looks back ``when:Nd`` (a couple of days),
so a fresh or gap-ridden database can never recover older coverage. This
script replays every compiled KeywordRule query over an explicit date range
using Google News' ``after:``/``before:`` search operators, sliced into
chunks so each query stays under the ~100-item RSS cap.

It reuses the exact ingest gates from ``workers.feed_fetch_tasks.fetch_feed``
(URL dedup, blocked publishers, allowlist, exclude/include keywords) EXCEPT
the recency/staleness gate — backfilled items are old on purpose. Full-text
fetch is chained for high-priority rules, same as the live pipeline.

Usage (inside the api or worker container)::

    python scripts/backfill_news.py --start 2026-05-11 --end 2026-06-11
    python scripts/backfill_news.py --start 2026-05-11 --end 2026-05-18 --feeds MASH
"""
from __future__ import annotations

import argparse
import random
import sys
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import feedparser  # noqa: E402
import httpx  # noqa: E402
from sqlalchemy import select  # noqa: E402

from app.database import SessionLocal  # noqa: E402
from app.filtering import (  # noqa: E402
    has_excluded_keyword,
    has_included_keyword,
    is_allowed_publisher,
    is_blocked_publisher,
    load_allowlist,
    load_filter_config,
    sanitize_published,
)
from app.models.article import Article, ArticleStatus  # noqa: E402
from app.models.document import (  # noqa: E402
    ExtractionMethod,
    ExtractionStatus,
    RawDocument,
)
from app.models.feed_config import KeywordRule  # noqa: E402
from app.query_builder import feed_queries, google_news_rss_url  # noqa: E402
from crawler.pacing import human_pause, maybe_macro_pause, pick_user_agent  # noqa: E402
from crawler.spiders.base_spider import content_hash, url_hash  # noqa: E402
from crawler.spiders.rss_spider import clean_title, strip_html  # noqa: E402
from workers.feed_fetch_tasks import _entry_publisher, _parse_published  # noqa: E402

_FETCH_TIMEOUT = 20.0


def _window_chunks(start: date, end: date, chunk_days: int):
    cur = start
    while cur < end:
        nxt = min(cur + timedelta(days=chunk_days), end)
        yield cur, nxt
        cur = nxt


def backfill_feed(feed_key: str, start: date, end: date, chunk_days: int) -> dict:
    counts = {
        "feed_key": feed_key, "requests": 0, "failed": 0, "found": 0,
        "new": 0, "duplicate": 0, "blocked": 0, "not_allowlisted": 0,
        "excluded": 0, "high_priority_fulltext": 0,
    }
    new_high: list[str] = []

    with SessionLocal() as db:
        queries = feed_queries(db, feed_key)
        if not queries:
            print(f"{feed_key}: no keyword rules — skipped")
            return counts
        fcfg = load_filter_config(db, feed_key)
        allow = load_allowlist(db)

        for q in queries:
            for w_start, w_end in _window_chunks(start, end, chunk_days):
                # before: is exclusive, so +1 day to include w_end itself.
                dated = (
                    f"{q['query']} after:{w_start.isoformat()} "
                    f"before:{(w_end + timedelta(days=1)).isoformat()}"
                )
                rss_url = google_news_rss_url(dated, recency_days=None)
                counts["requests"] += 1
                # Same human-pacing layer as the live fetch_feed task — the
                # shared "google" macro-rate scope is what keeps this IP off
                # Google's 503 "Sorry" blocklist.
                human_pause()
                maybe_macro_pause(scope="google")
                try:
                    resp = httpx.get(
                        rss_url,
                        headers={
                            "User-Agent": pick_user_agent(),
                            "Accept": "application/rss+xml,application/xml,text/xml,*/*",
                            "Accept-Language": "en-US,en;q=0.9",
                        },
                        timeout=_FETCH_TIMEOUT,
                        follow_redirects=True,
                    )
                    if resp.status_code in (429, 503):
                        print(
                            f"ABORT {feed_key}: Google returned {resp.status_code} "
                            "(rate-limited) — cool off and rerun later.",
                            flush=True,
                        )
                        counts["failed"] += 1
                        return counts
                    feed = feedparser.parse(resp.text)
                except Exception as exc:  # noqa: BLE001
                    print(f"  {feed_key} {w_start}..{w_end}: fetch failed: {exc}", flush=True)
                    counts["failed"] += 1
                    continue

                entries = feed.entries or []
                counts["found"] += len(entries)

                for entry in entries:
                    link = entry.get("link")
                    if not link:
                        continue
                    uh = url_hash(link)
                    if db.query(RawDocument.id).filter(RawDocument.url_hash == uh).first():
                        counts["duplicate"] += 1
                        continue
                    if is_blocked_publisher(link, fcfg["blocked_publishers"]):
                        counts["blocked"] += 1
                        continue
                    if (
                        allow["enabled"]
                        and allow["patterns"]
                        and not is_allowed_publisher(link, _entry_publisher(entry), allow["patterns"])
                    ):
                        counts["not_allowlisted"] += 1
                        continue

                    title = clean_title(entry.get("title", ""))
                    summary = (
                        strip_html(entry.get("summary", ""))
                        or strip_html(entry.get("description", ""))
                        or title
                    )
                    snippet = f"{title}\n\n{summary}" if summary != title else title

                    if has_excluded_keyword(f"{title} {summary}", fcfg["exclude_keywords"]):
                        counts["excluded"] += 1
                        continue
                    if fcfg["include_keywords"] and not has_included_keyword(
                        f"{title} {summary}", fcfg["include_keywords"]
                    ):
                        counts["excluded"] += 1
                        continue

                    published = sanitize_published(_parse_published(entry))
                    raw_doc = RawDocument(
                        url=link,
                        url_hash=uh,
                        extracted_text=snippet,
                        fetched_at=datetime.now(timezone.utc),
                        http_status=getattr(resp, "status_code", None),
                        content_hash=content_hash(snippet),
                        extraction_method=ExtractionMethod.rss,
                        word_count=len(snippet.split()),
                        extraction_status=ExtractionStatus.pending,
                    )
                    db.add(raw_doc)
                    db.flush()
                    article = Article(
                        raw_doc_id=raw_doc.id,
                        url=link,
                        title=title,
                        publisher=_entry_publisher(entry),
                        published_at=published,
                        scraped_at=datetime.now(timezone.utc),
                        cleaned_text=snippet,
                        feed_key=feed_key,
                        keyword_priority=q["priority"],
                        keyword_group=q["group_no"],
                        status=ArticleStatus.processing,
                    )
                    db.add(article)
                    db.flush()
                    counts["new"] += 1
                    if (q["priority"] or "").lower() == "high":
                        new_high.append(str(raw_doc.id))
                db.commit()

    # Chain high-priority items into full-text fetch on the rate-capped queue.
    if new_high:
        from workers.crawl_tasks import fetch_full_text

        for raw_doc_id in new_high:
            fetch_full_text.apply_async(
                (raw_doc_id,), countdown=random.randint(60, 1800), queue="crawl_low"
            )
        counts["high_priority_fulltext"] = len(new_high)

    print(f"{feed_key}: {counts}")
    return counts


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--start", required=True, type=date.fromisoformat)
    parser.add_argument("--end", required=True, type=date.fromisoformat)
    parser.add_argument("--chunk-days", type=int, default=5)
    parser.add_argument(
        "--feeds",
        default="",
        help="Comma-separated feed keys; default = every feed that has keyword rules",
    )
    args = parser.parse_args()
    if args.end <= args.start:
        print("--end must be after --start", file=sys.stderr)
        return 2

    if args.feeds:
        feeds = [f.strip().upper() for f in args.feeds.split(",") if f.strip()]
    else:
        with SessionLocal() as db:
            feeds = sorted(
                k for (k,) in db.execute(select(KeywordRule.feed_key).distinct()).all() if k
            )
    print(f"Backfilling {feeds} from {args.start} to {args.end} ({args.chunk_days}-day chunks)")

    totals = {"new": 0, "duplicate": 0, "found": 0}
    for feed_key in feeds:
        c = backfill_feed(feed_key, args.start, args.end, args.chunk_days)
        for k in totals:
            totals[k] += c[k]
    print(f"DONE: {totals}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

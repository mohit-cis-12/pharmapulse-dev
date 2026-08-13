"""Feed-fetch tasks — the keyword-rule-driven RSS pipeline.

Each ``KeywordRule`` row is compiled by ``app.query_builder`` into one Google
News RSS Search URL; ``fetch_feed`` walks every URL for a given feed (MASH /
AUD / ALD), persists new items as ``RawDocument`` + ``Article`` rows, and
chains the result straight into full-text fetch → enrichment. The query IS
the relevance filter — there is no Stage A/B/C funnel.
"""
from __future__ import annotations

import logging
import random
import time
from datetime import datetime, timedelta, timezone

import feedparser
import httpx
from sqlalchemy import select

from app.config import settings
from app.database import SessionLocal
from app.models.article import Article, ArticleStatus
from app.models.feed_fetch_state import FeedFetchState
from app.models.document import (
    ExtractionMethod,
    ExtractionStatus,
    RawDocument,
)
from app.filtering import (
    has_excluded_keyword,
    has_included_keyword,
    is_allowed_publisher,
    is_blocked_publisher,
    is_stale,
    load_allowlist,
    load_filter_config,
    sanitize_published,
    record_fetch_attempt,
)
from app.query_builder import feed_queries
from crawler.pacing import human_pause, maybe_macro_pause, pick_user_agent
from crawler.spiders.base_spider import content_hash, url_hash
from crawler.spiders.rss_spider import clean_title, strip_html
from workers.celery_app import celery_app

logger = logging.getLogger(__name__)

_FETCH_TIMEOUT = 20.0

# Circuit breaker: abort a Google News sweep after this many CONSECUTIVE 429/503
# responses. Google soft-blocks the IP under load; continuing to fire the
# remaining queries only deepens the block and returns nothing.
_MAX_CONSECUTIVE_BLOCKS = 3

# Anything older than this is dropped at ingest time. Google News' when:1d
# already filters server-side but isn't strict — leftover 30-hour items still
# show up. Pair with that operator for a real "today only" feed.
FRESHNESS_HOURS = 24


def _entry_publisher(entry) -> str | None:
    """Extract the publisher name from a Google News RSS entry.

    Google News wraps each item with ``<source>Reuters</source>`` (and
    feedparser surfaces it as ``entry.source.title``). Falls back to the
    entry's ``author`` field if no ``<source>`` is present.
    """
    src = entry.get("source")
    if isinstance(src, dict):
        title = src.get("title") or src.get("href")
        if title:
            return str(title)[:512]
    author = entry.get("author")
    if author:
        return str(author)[:512]
    return None


def _parse_published(entry) -> datetime | None:
    """Convert feedparser's struct_time into a tz-aware datetime, if present."""
    parsed = entry.get("published_parsed") or entry.get("updated_parsed")
    if not parsed:
        return None
    try:
        return sanitize_published(datetime(*parsed[:6], tzinfo=timezone.utc))
    except (TypeError, ValueError):
        return None


@celery_app.task(
    name="workers.feed_fetch_tasks.fetch_feed",
    bind=True,
    max_retries=3,
    retry_backoff=True,
)
def fetch_feed(self, feed_key: str) -> dict:
    """Fetch every Google News RSS query for one feed and queue enrichment.

    Returns a counts dict — total queries, items found, new vs duplicate URLs,
    and the list of new raw_doc ids that were chained into full-text fetch.
    """
    from workers.crawl_tasks import fetch_full_text

    feed_key = (feed_key or "").upper()
    counts: dict = {
        "feed_key": feed_key,
        "queries": 0,
        "queries_failed": 0,
        "urls_found": 0,
        "urls_new": 0,
        "urls_duplicate": 0,
        "urls_stale": 0,
        "urls_blocked": 0,
        "urls_not_allowlisted": 0,
        "urls_excluded": 0,
        "new_raw_doc_ids": [],
    }

    # Decouple Beat trigger time from actual HTTP fire. Beat fires the three
    # feeds 10 min apart on the dot, which is exactly the kind of pattern
    # Google's bot detector locks onto. A 0-60 s upfront jitter spreads the
    # actual request burst out so two consecutive cycles never look identical.
    initial_delay = random.uniform(0, 60)
    logger.info("fetch_feed %s: initial jitter %.1fs", feed_key, initial_delay)
    time.sleep(initial_delay)

    with SessionLocal() as db:
        queries = feed_queries(db, feed_key)
        counts["queries"] = len(queries)
        if not queries:
            logger.info("fetch_feed: no keyword rules for feed %s", feed_key)
            return counts

        # CLAIM the feed for the google channel up front — BEFORE the long, paced
        # query sweep, not only at completion. A many-rule feed (BC_HRP: 200+
        # rules) sweeps for ~25 min, longer than the 15-min google dispatch
        # interval, so stamping only at the end let every intervening dispatch
        # tick re-enqueue a DUPLICATE concurrent sweep (4+ piled up and hammered
        # Google News into 503s). The up-front stamp makes the feed "not due"
        # while this fetch is in flight; the end-of-run stamp below refreshes it.
        record_fetch_attempt(db, feed_key, channel="google")

        # User-tunable filter config — blocked publishers, exclude keywords,
        # recency window — applied to every Google News result at ingest.
        fcfg = load_filter_config(db, feed_key)

        # The global trusted-source allowlist — when enabled, only articles
        # from trusted publishers are ingested.
        allow = load_allowlist(db)

        # RESUME WHERE THE LAST SWEEP STOPPED.
        #
        # The circuit breaker below is correct — plowing through 200 more queries while
        # soft-blocked only deepens the block. But the queries are ordered `tab, position` and the
        # sweep always started at index 0, so the rules the abort skipped were THE SAME ONES every
        # single run. BC_HRP has ~226 rules and sweeps for ~25 min at 12 req/60s, so its tail could
        # go unfetched indefinitely with nothing reporting it — and under admission-by-keyword a
        # rule that never fetches is a permanent, silent blind spot.
        #
        # Rotating by a persisted cursor makes the abort a genuine DEFERRAL: whatever was cut off
        # is fetched first next time. `feed_fetch_state.cursor` is a JSONB column that already
        # exists per (feed, channel) for exactly this, so no migration.
        state = db.get(FeedFetchState, (feed_key, "google"))
        resume_at = 0
        if state is not None and isinstance(state.cursor, dict):
            try:
                resume_at = int(state.cursor.get("resume_at") or 0) % len(queries)
            except (TypeError, ValueError):
                resume_at = 0
        if resume_at:
            queries = queries[resume_at:] + queries[:resume_at]
            logger.info("fetch_feed %s: resuming at rule %d/%d (previous sweep was cut short)",
                        feed_key, resume_at, len(queries))

        consecutive_blocks = 0   # circuit breaker for Google rate-limiting (429/503)
        for idx, q in enumerate(queries):
            # Pace every Google News RSS hit through the shared human-pacing
            # layer. Weighted random 2-40 s with a hard 12-req/60 s ceiling
            # via the "google" macro-rate scope. First query has no preceding
            # delay (the upfront initial_delay above handles cold-start).
            if idx > 0:
                human_pause()
                maybe_macro_pause(scope="google")
            try:
                resp = httpx.get(
                    q["rss_url"],
                    headers={
                        "User-Agent": pick_user_agent(),
                        "Accept": "application/rss+xml,application/xml,text/xml,*/*",
                        "Accept-Language": "en-US,en;q=0.9",
                    },
                    timeout=_FETCH_TIMEOUT,
                    follow_redirects=True,
                )
            except Exception as exc:  # noqa: BLE001
                logger.warning(
                    "fetch_feed: query %s failed: %s", q["rule_id"], exc
                )
                counts["queries_failed"] += 1
                continue

            # Circuit breaker: a 429/503 means Google is rate-limiting this IP.
            # Plowing through the remaining 200+ queries while blocked only
            # deepens and prolongs the soft-block (and returns nothing). Bail out
            # of the whole sweep after a few consecutive blocks so the feed backs
            # off; its per-channel stamp is already set, so it won't retry until
            # the next cadence window — by which time the block has cleared.
            if resp.status_code in (429, 503):
                counts["queries_failed"] += 1
                consecutive_blocks += 1
                if consecutive_blocks >= _MAX_CONSECUTIVE_BLOCKS:
                    # Record where we stopped, in ABSOLUTE rule terms, so the next sweep picks up
                    # the rules this one never reached instead of starting from the top again.
                    counts["resume_at"] = (resume_at + idx) % len(queries)
                    counts["queries_skipped"] = len(queries) - (idx + 1)
                    logger.warning(
                        "fetch_feed %s: Google rate-limited (%d consecutive %s) — aborting after "
                        "%d/%d queries; %d rules NOT fetched this run, next sweep resumes at %d",
                        feed_key, consecutive_blocks, resp.status_code, idx + 1, len(queries),
                        counts["queries_skipped"], counts["resume_at"],
                    )
                    counts["rate_limited"] = True
                    break
                continue
            consecutive_blocks = 0

            feed = feedparser.parse(resp.text)
            entries = feed.entries or []
            counts["urls_found"] += len(entries)

            for entry in entries:
                link = entry.get("link")
                if not link:
                    continue
                uh = url_hash(link)

                # URL-level dedup against everything we've ever fetched.
                if (
                    db.query(RawDocument.id)
                    .filter(RawDocument.url_hash == uh)
                    .first()
                ):
                    counts["urls_duplicate"] += 1
                    continue

                # Noise filter: drop results from blocked publishers.
                if is_blocked_publisher(link, fcfg["blocked_publishers"]):
                    counts["urls_blocked"] += 1
                    continue

                # Trusted-source allowlist: keep only results from trusted
                # publishers so syndicated copies never reach AI enrichment.
                if (
                    allow["enabled"]
                    and allow["patterns"]
                    and not is_allowed_publisher(
                        link, _entry_publisher(entry), allow["patterns"]
                    )
                ):
                    counts["urls_not_allowlisted"] += 1
                    continue

                title = clean_title(entry.get("title", ""))
                summary = (
                    strip_html(entry.get("summary", ""))
                    or strip_html(entry.get("description", ""))
                    or title
                )
                snippet = f"{title}\n\n{summary}" if summary != title else title

                # Noise filter: drop results containing an exclude keyword.
                if has_excluded_keyword(
                    f"{title} {summary}", fcfg["exclude_keywords"]
                ):
                    counts["urls_excluded"] += 1
                    continue

                # Required-topic gate: when include keywords are set, the result
                # must contain at least one — drops off-topic therapeutic areas
                # (e.g. oncology / cardiology news a fuzzy query pulled in).
                if fcfg["include_keywords"] and not has_included_keyword(
                    f"{title} {summary}", fcfg["include_keywords"]
                ):
                    counts["urls_excluded"] += 1
                    continue

                # Freshness gate: drop entries older than the feed's recency
                # window. Missing dates are kept — Google News' when:Nd already
                # filtered server-side, and many publishers omit the field.
                published = _parse_published(entry)
                if is_stale(published, fcfg["recency_hours"]):
                    counts["urls_stale"] += 1
                    continue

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
                # B3 EXPANSION (dormant flag-off): attach this single surfacing feed as a
                # keyword_rule row (Google News path matches one feed per task). Flag OFF -> no-op.
                if settings.ingest_nm_expand:
                    from app.membership import attach_article_to_feeds
                    attach_article_to_feeds(db, article.id, [
                        {"feed_key": feed_key, "routing_basis": "keyword_rule",
                         "matched_by": "google_news", "keyword_priority": q["priority"],
                         "keyword_group": q["group_no"], "matched_rule_id": q["rule_id"]}
                    ])

                counts["new_raw_doc_ids"].append(str(raw_doc.id))
                counts["urls_new"] += 1

            db.commit()

    # Chain each new raw doc into full-text fetch → enrichment. Done outside
    # the session so a slow chain doesn't hold the DB connection open.
    # Priority gate: 'high' fires immediately on the 'crawl' queue, 'medium'
    # is delayed 1-10 min onto the rate-capped 'crawl_low' queue, and
    # 'low'/unset stays as snippet-only (RSS body is already on the article).
    with SessionLocal() as db:
        priorities: dict[str, str] = {}
        if counts["new_raw_doc_ids"]:
            rows = db.execute(
                select(Article.raw_doc_id, Article.keyword_priority).where(
                    Article.raw_doc_id.in_(counts["new_raw_doc_ids"])
                )
            ).all()
            for raw_doc_id, priority in rows:
                priorities[str(raw_doc_id)] = (priority or "").lower()

    # EVERY article gets a full-text attempt. Crawl DEPTH used to follow the analyst's band —
    # 'low'/unset was skipped entirely and kept only its RSS snippet — which quietly meant that
    # marking a keyword row LOW also decided the article would never be read in full. That was
    # tolerable when the band was a computed triage score; it is not now that the band is an
    # analyst's watchlist judgement and a second AI pass reads the body to match alert criteria.
    # A LOW article can still be alert-worthy, so it must still be readable.
    #
    # The band now sets only the PACE, in three tiers rather than two. This matters because the
    # change moves a whole cohort onto `crawl_low` that never used to be fetched at all — the
    # low/unset rows. Sending those at the same 60-600s jitter as medium would have them compete
    # head-on with the band an analyst actually flagged, on the same lane that the dispatcher
    # backlog fix exists to keep drainable. So low/unset gets a wider, later window: everything
    # is still read in full, but what the analyst marked up is read first.
    #
    # Where the fetch is blocked or fails the article keeps its snippet and the alert pass decides
    # on the headline — recorded on the verdict so a headline-only call is visible, never silent.
    for raw_doc_id in counts["new_raw_doc_ids"]:
        priority = priorities.get(raw_doc_id, "")
        if priority == "high":
            fetch_full_text.delay(raw_doc_id)
        else:
            window = (60, 600) if priority == "medium" else (300, 1800)
            fetch_full_text.apply_async(
                (raw_doc_id,),
                countdown=random.randint(*window),
                queue="crawl_low",
            )

    # Stamp the fetch attempt so the UI's "Last fetch" stat advances every
    # tick — even when no articles passed the gates this run. channel="google"
    # stamps the per-channel feed_fetch_state row the dispatcher reads for the
    # google cadence (must be separate from the publisher stamp).
    with SessionLocal() as db:
        record_fetch_attempt(db, feed_key, channel="google")
        # Persist (or clear) the resume point. A sweep that RAN TO COMPLETION resets to 0 so the
        # next one starts at the top; one that was cut short leaves the index of the first rule it
        # never reached, which the next sweep rotates to. Written after record_fetch_attempt
        # because that call is what creates the row when it does not exist yet.
        state = db.get(FeedFetchState, (feed_key, "google"))
        if state is not None:
            cur = dict(state.cursor or {})
            cur["resume_at"] = int(counts.get("resume_at") or 0)
            state.cursor = cur
            db.commit()

    if counts.get("queries_skipped"):
        # Never let a truncated sweep look like a quiet one. Under admission-by-keyword these
        # rules produce no articles at all, so silence here reads as "nothing was published".
        logger.warning("fetch_feed %s: %d keyword rules were NOT searched this run",
                       feed_key, counts["queries_skipped"])

    logger.info(
        "fetch_feed %s: queries=%s found=%s new=%s dup=%s blocked=%s "
        "not_allowlisted=%s excluded=%s stale=%s",
        feed_key,
        counts["queries"],
        counts["urls_found"],
        counts["urls_new"],
        counts["urls_duplicate"],
        counts["urls_blocked"],
        counts["urls_not_allowlisted"],
        counts["urls_excluded"],
        counts["urls_stale"],
    )
    return counts

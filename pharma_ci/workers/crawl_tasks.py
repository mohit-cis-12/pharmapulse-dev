"""Crawl-queue tasks — batch dispatch, per-source crawling and health checks."""
from __future__ import annotations

import logging
import random
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, or_, select
from sqlalchemy.exc import SQLAlchemyError

from app.database import SessionLocal
from app.models.document import ExtractionMethod, ExtractionStatus, RawDocument
from app.models.source import (
    CrawlRunStatus,
    ScrapingMethod,
    Source,
    SourceCrawlRun,
    SourceStatus,
)
from workers.celery_app import celery_app

logger = logging.getLogger(__name__)

# Minimum words a fetched body must have to count as a real full article;
# below this the RSS snippet is kept instead.
MIN_FULL_TEXT_WORDS = 90

# Sources are spread across staggered batch groups so we never crawl all
# 1000 at once. dispatch_crawl_batch fires every 30 min; this picks the slot.
# Placeholder sources land in batch_1..batch_11 (see scripts/seed_sources.py).
BATCH_GROUPS = [f"batch_{i}" for i in range(1, 12)]
NAMED_BATCH_GROUPS = [
    "regulators",
    "company_ir",
    "clinical",
    "trade_press",
    "newswires",
]


@celery_app.task(name="workers.crawl_tasks.dispatch_crawl_batch")
def dispatch_crawl_batch() -> dict:
    """Pick the crawl batch due this slot and fan out one task per active source.

    Runs every 30 minutes via Celery Beat. Staggered scheduling keeps the crawl
    load flat across the hour instead of spiking 1000 fetches at once.
    """
    # Half-hour slot index keeps consecutive runs on different batches.
    slot = int(datetime.now(timezone.utc).timestamp() // 1800)
    all_groups = NAMED_BATCH_GROUPS + BATCH_GROUPS
    batch_group = all_groups[slot % len(all_groups)]

    dispatched = 0
    with SessionLocal() as db:
        source_ids = (
            db.execute(
                select(Source.id).where(
                    Source.status == SourceStatus.active,
                    Source.crawl_batch_group == batch_group,
                )
            )
            .scalars()
            .all()
        )
        for source_id in source_ids:
            crawl_source.delay(str(source_id))
            dispatched += 1

    logger.info("Dispatched %s crawl tasks for batch %s", dispatched, batch_group)
    return {"batch_group": batch_group, "dispatched": dispatched}


@celery_app.task(name="workers.crawl_tasks.dispatch_listing_sources")
def dispatch_listing_sources() -> dict:
    """Fan out a crawl for every active listing-page source — the ~30-min monitor.

    Targets sources whose ``scraping_method`` is ``scrapy`` / ``playwright`` (the
    company news / PR pages the multi-step monitor watches). Each ``crawl_source``
    is staggered a few seconds apart so 25-50 stealth fetches don't burst at once.
    This dispatches *all* such sources every tick, which is right for the launch
    scale; at ~1000 sources switch to the batched :func:`dispatch_crawl_batch`.
    """
    dispatched = 0
    with SessionLocal() as db:
        # Honour each source's crawl_frequency_minutes: a source is "due" only
        # when its last check is older than its interval (5-min grace so a
        # freq=30 source still fires every 30-min tick). This previously fired
        # EVERY active source every tick regardless of frequency — which made a
        # per-source slow cadence impossible. Honouring the field is what lets
        # the heavier force_browser company sites run at e.g. 240 min while the
        # rest stay at 30, and it trims redundant crawls fleet-wide.
        due = or_(
            Source.last_checked_at.is_(None),
            Source.last_checked_at
            <= func.now()
            - func.make_interval(
                0, 0, 0, 0, 0, func.greatest(Source.crawl_frequency_minutes - 5, 1)
            ),
        )
        source_ids = (
            db.execute(
                select(Source.id).where(
                    Source.status == SourceStatus.active,
                    Source.scraping_method.in_(
                        [ScrapingMethod.scrapy, ScrapingMethod.playwright]
                    ),
                    due,
                )
            )
            .scalars()
            .all()
        )
        for i, source_id in enumerate(source_ids):
            # ~5 s stagger (+jitter) spreads the burst so the fleet never fires
            # on a mechanical cadence (50 sources → last fires at ~4-5 min).
            crawl_source.apply_async(
                (str(source_id),),
                countdown=i * 5 + random.uniform(0, 4),
                queue="crawl",
            )
            dispatched += 1

    logger.info("dispatch_listing_sources: dispatched %s source crawls", dispatched)
    return {"dispatched": dispatched}


@celery_app.task(name="workers.crawl_tasks.dispatch_rss_sources")
def dispatch_rss_sources() -> dict:
    """Fan out a crawl for every active RSS source — the feed-poll monitor.

    The two batch dispatchers above (and the old ``dispatch_crawl_batch``) are
    the only paths that route ``rss`` sources through :func:`crawl_source` →
    ``run_rss_crawl``. ``dispatch_crawl_batch`` is not on the Beat schedule, so
    without this task the curated direct RSS feeds (FiercePharma, Endpoints, …)
    would never be polled. API sources are excluded: they have dedicated
    connectors and the RSS spider can't parse their JSON payloads.
    """
    dispatched = 0
    with SessionLocal() as db:
        source_ids = (
            db.execute(
                select(Source.id).where(
                    Source.status == SourceStatus.active,
                    Source.scraping_method == ScrapingMethod.rss,
                )
            )
            .scalars()
            .all()
        )
        for i, source_id in enumerate(source_ids):
            crawl_source.apply_async(
                (str(source_id),),
                countdown=i * 5 + random.uniform(0, 4),
                queue="crawl",
            )
            dispatched += 1

    logger.info("dispatch_rss_sources: dispatched %s source crawls", dispatched)
    return {"dispatched": dispatched}


#: Exceptions that can only mean OUR code broke. A publisher's website cannot cause a TypeError
#: inside lxml or a DataError inside psycopg2 — those are ours, and charging them to the source is
#: exactly how AbbVie's newsroom was retired at 14 consecutive failures while the site was fine.
#:
#: Deliberately a CLOSED allow-list rather than "everything except network errors". Anything not
#: named here keeps today's behaviour, so this change can only ever REDUCE false failure marks —
#: it can never make a genuinely dead site look healthy, which is the direction that would hurt.
_INTERNAL_EXC = (
    TypeError,        # lxml: "Type 'NoneType' cannot be serialized."
    AttributeError,
    KeyError,
    IndexError,
    NameError,
    SQLAlchemyError,  # incl. psycopg2 DataError — e.g. a URL past raw_documents.url's 2048 chars
)


# Self-healing backoff: a source that has just broken is re-probed soon; one that
# keeps failing is backed off exponentially so we neither hammer it nor trigger
# bot-detection — capped at a weekly retry. cf=0/1→6h, 2→12h, 3→24h … 6+→7d.
def _recovery_backoff_hours(consecutive_failures: int) -> int:
    return min(6 * (2 ** max((consecutive_failures or 0) - 1, 0)), 168)


@celery_app.task(name="workers.crawl_tasks.dispatch_recovery_probes")
def dispatch_recovery_probes() -> dict:
    """Re-crawl degraded/failed sources on a backoff so they can self-heal.

    The regular dispatchers only fan out ``active`` sources, so without this a
    source that breaks once is frozen out of the rotation forever (it can never
    earn the successful crawl that would flip it back to ``active``). This hourly
    sweep re-probes each unhealthy source once its per-source backoff window has
    elapsed; a success heals it via :func:`crawl_source`, a failure just extends
    the backoff.
    """
    now = datetime.now(timezone.utc)
    probed = 0
    with SessionLocal() as db:
        sources = (
            db.execute(
                select(Source).where(
                    Source.status.in_([SourceStatus.degraded, SourceStatus.failed])
                )
            )
            .scalars()
            .all()
        )
        due = []
        for s in sources:
            backoff = timedelta(hours=_recovery_backoff_hours(s.consecutive_failures))
            if s.last_checked_at is None or (now - s.last_checked_at) >= backoff:
                due.append(s.id)
        for i, source_id in enumerate(due):
            crawl_source.apply_async(
                (str(source_id),),
                countdown=i * 5 + random.uniform(0, 4),
                queue="crawl",
            )
            probed += 1

    logger.info("dispatch_recovery_probes: re-probed %s unhealthy sources", probed)
    return {"probed": probed, "candidates": len(sources)}


@celery_app.task(
    name="workers.crawl_tasks.crawl_source",
    bind=True,
    max_retries=3,
    retry_backoff=True,
)
def crawl_source(self, source_id: str) -> dict:
    """Crawl a single source, recording a SourceCrawlRun audit row.

    The actual fetch is delegated to the Scrapy / RSS / API spiders; this task
    owns the run lifecycle and hands new URLs to the filter pipeline.
    """
    with SessionLocal() as db:
        source = db.get(Source, source_id)
        if source is None:
            logger.warning("crawl_source: source %s not found", source_id)
            return {"source_id": source_id, "status": "not_found"}

        # Re-read the pause flag AT RUN TIME, not just at dispatch time.
        #
        # Routing and status are both evaluated when a task is PUBLISHED, so pausing a
        # source did nothing to the work already sitting in the queue — and that queue runs
        # tens of thousands deep. On 2026-08-07 staging carried 23,278 queued crawl_source
        # tasks; pausing a source would have kept billing DeepSeek for the articles those
        # tasks produced for roughly a day. "Paused" has to mean paused now, not paused
        # once the backlog clears.
        #
        # ONLY `paused` is skipped, deliberately — it is the one status that means an
        # operator said "stop". `failed` and `degraded` are health states that
        # remediate_sources.py legitimately re-crawls to test for recovery (it sets
        # status=active before enqueueing, so it is unaffected either way), and the
        # force-scrape API already rejects a paused source with a 400 before it ever
        # dispatches. So no existing caller changes behaviour; only stale queued work does.
        if source.status == SourceStatus.paused:
            logger.info("crawl_source: %s is paused — skipping queued crawl", source_id)
            return {"source_id": source_id, "status": "paused_skipped"}

        run = SourceCrawlRun(
            source_id=source.id,
            started_at=datetime.now(timezone.utc),
            status=CrawlRunStatus.running,
            worker_id=self.request.hostname,
        )
        db.add(run)
        source.last_checked_at = datetime.now(timezone.utc)
        db.commit()
        db.refresh(run)

        try:
            # Route to the right discovery engine by scraping method:
            #   scrapy / playwright → multi-step listing crawl (stealth-fetch a
            #     company news/PR page, extract recent article links, hybrid
            #     CSS→heuristic→LLM). This is the ~1000-URL monitor.
            #   rss / api           → the existing RSS spider.
            # Both persist RawDocument rows and return the same counts shape.
            if source.scraping_method in (
                ScrapingMethod.scrapy,
                ScrapingMethod.playwright,
            ):
                from crawler.spiders.listing_spider import run_listing_crawl

                result = run_listing_crawl(source)
            else:
                from crawler.spiders.rss_spider import run_rss_crawl

                result = run_rss_crawl(source)

            run.status = CrawlRunStatus.success
            run.finished_at = datetime.now(timezone.utc)
            run.urls_found = result.get("urls_found", 0)
            run.urls_new = result.get("urls_new", 0)
            run.urls_duplicate = result.get("urls_duplicate", 0)
            run.bytes_downloaded = result.get("bytes_downloaded", 0)
            run.proxy_used = result.get("proxy_used", False)

            source.last_success_at = datetime.now(timezone.utc)
            source.consecutive_failures = 0
            # A successful crawl heals any unhealthy state. Previously this only
            # reset `degraded`, so a source that recovered while marked `failed`
            # stayed pinned at `failed` forever — recover from both here.
            if source.status in (SourceStatus.degraded, SourceStatus.failed):
                source.status = SourceStatus.active
            # DOM-change early warning: a structural shift with *zero* yield implies
            # the listing was redesigned and the parser is fully broken — flag it.
            # Events/calendar pages legitimately surface only 1-2 items, so we no
            # longer degrade on a merely-thin (<3) yield, which caused flapping.
            dom_sig = result.get("dom_signature")
            if dom_sig:
                if result.get("dom_changed") and run.urls_found == 0:
                    logger.warning(
                        "crawl_source: DOM change + zero yield for %s — degrading", source.id
                    )
                    source.status = SourceStatus.degraded
                source.dom_signature = dom_sig
                source.dom_last_checked = datetime.now(timezone.utc)
            db.commit()

            # Hand new raw documents to the full-text fetch stage; it
            # captures the WHOLE article, then chains into Stage A.
            for raw_doc_id in result.get("new_raw_doc_ids", []):
                fetch_full_text.delay(str(raw_doc_id))

            return {"source_id": source_id, "status": "success", **result}

        except Exception as exc:  # noqa: BLE001
            run.status = CrawlRunStatus.failed
            run.finished_at = datetime.now(timezone.utc)

            # WHOSE FAULT WAS IT? This block used to charge every exception to the publisher —
            # network timeouts and our own TypeErrors alike — and the cost compounded four ways:
            # the source was marked `failed`, dropped out of the active rotation, backed off by
            # `_recovery_backoff_hours` (14 failures -> a WEEKLY probe), and queued for LLM-driven
            # repair by `app/source_repair.py`. Measured on production 2026-08-17, that is how
            # AbbVie's News Center ended up retired at 14 consecutive failures and Amgen's
            # investor page degraded — from `Type 'NoneType' cannot be serialized.`, an lxml raise
            # on the listing path. Neither site was ever down.
            if isinstance(exc, _INTERNAL_EXC):
                # OURS. Recorded loudly and prefixed so it stays findable, but it says nothing
                # about the publisher, so it must not touch their health. The retry below is
                # unchanged — no scheduling behaviour moves.
                run.error = f"INTERNAL {type(exc).__name__}: {exc}"
                db.commit()
                logger.exception(
                    "crawl_source INTERNAL fault for %s — source health left untouched", source_id
                )
            else:
                # THEIRS. Byte-identical to the behaviour this has always had.
                run.error = str(exc)
                source.failure_count += 1
                source.consecutive_failures += 1
                if source.consecutive_failures >= 5:
                    source.status = SourceStatus.failed
                elif source.consecutive_failures >= 2:
                    source.status = SourceStatus.degraded
                db.commit()
                logger.exception("crawl_source failed for %s", source_id)
            raise self.retry(exc=exc) from exc


@celery_app.task(name="workers.crawl_tasks.fetch_full_text")
def fetch_full_text(raw_doc_id: str) -> dict:
    """Fetch the real article page and replace the feed snippet with the
    WHOLE article body, then chain straight into enrichment.

    The fetch upgrades the RSS snippet to the whole article via trafilatura,
    or — on a block / paywall / non-HTML payload — keeps the snippet. Either
    way the cleaned text is copied onto the matching Article row and
    ``enrich_article`` is enqueued. The Stage A/B/C funnel is retired; the
    Google News query that produced this URL IS the relevance filter.
    """
    from crawler.fetcher import fetch_and_extract
    from crawler.spiders.base_spider import content_hash
    from sqlalchemy import select

    from app.models.article import Article
    from workers.enrich_tasks import enrich_article

    with SessionLocal() as db:
        raw = db.get(RawDocument, raw_doc_id)
        if raw is None:
            return {"raw_doc_id": raw_doc_id, "status": "not_found"}

        result = fetch_and_extract(raw.url)
        # A bot-block / error interstitial (Cloudflare "Checking your browser" on
        # pubmed.ncbi.nlm.nih.gov, "Access denied", "Page not found") is NOT the
        # article — its <title>/body must never replace the real listing/API
        # title+snippet. Treat such a fetch as a failed upgrade and keep the snippet.
        from app.materiality import is_interstitial_title as _is_interstitial
        if result and _is_interstitial(result.get("title")):
            result = None
        if result and result["word_count"] >= MIN_FULL_TEXT_WORDS:
            title = (result.get("title") or "").strip()
            body = (result.get("text") or "").strip()
            raw.extracted_text = f"{title}\n\n{body}" if title else body
            raw.word_count = len(raw.extracted_text.split())
            raw.content_hash = content_hash(raw.extracted_text)
            raw.extraction_method = ExtractionMethod.trafilatura
            raw.extraction_quality_score = result.get("quality")
            raw.http_status = result.get("http_status")
            raw.extraction_status = ExtractionStatus.success
            outcome = "full_text"
        else:
            # Reachable-but-thin, blocked or paywalled — keep the RSS snippet
            # the spider already stored.
            raw.extraction_status = ExtractionStatus.failed
            if result is not None:
                raw.http_status = result.get("http_status")
            outcome = "snippet_fallback"
        words = raw.word_count

        # Resolve the Google News redirect to the real publisher URL so the
        # UI's "source" link goes directly to the publisher and never hits
        # Google's bot-block endpoint.
        final_url = ""
        if result is not None:
            final_url = (result.get("final_url") or "").strip()

        # Copy the (possibly upgraded) text onto the matching Article and
        # hand it to the enrichment queue. Articles created by the old
        # crawl_source path may not exist yet — skip chaining in that case.
        article = db.execute(
            select(Article).where(Article.raw_doc_id == raw.id)
        ).scalar_one_or_none()
        article_id = None
        if article is not None:
            article.cleaned_text = raw.extracted_text
            article.word_count = words

            # Is this row from a query-API connector (CT.gov / PubMed / SEC / openFDA)?
            # Resolved BEFORE the title refresh: an API title is authoritative and must
            # never be replaced by the fetched page's <title>. Also reused by the
            # recency check below.
            from app.models.source import Source
            from crawler.clinicaltrials import is_clinicaltrials_url
            from crawler.openfda import is_openfda_url
            from crawler.pubmed import is_pubmed_url
            from crawler.sec_edgar import is_sec_url
            src = db.get(Source, article.source_id) if article.source_id else None
            is_api = bool(src) and (
                is_clinicaltrials_url(src.url) or is_openfda_url(src.url)
                or is_sec_url(src.url) or is_pubmed_url(src.url)
            )

            # Refresh the DISPLAY title from the article PAGE (the extractor's clean <title>/h1)
            # when it improves on the listing-tier title. Listing anchors carry corrupted headlines
            # — a raw CDATA wrapper, a leading rank badge ("5 …"), or a scraped date label
            # ("June 30, 2026 …") — that also poison the relevance + dedup gates. clean_title
            # unwraps CDATA/entities; only overwrite with a real (non-"(untitled)") result.
            #
            # NEVER for an API row: CT.gov's page <title> is the site chrome
            # "Study Details | NCT… | ClinicalTrials.gov" and PubMed's is "<title> - PubMed" —
            # boilerplate that would clobber the connector's clean title AND give the same
            # trial two different titles across sources, defeating dedup.
            page_title = (result or {}).get("title") if result else None
            if page_title and not is_api:
                from crawler.spiders.rss_spider import clean_title
                _ct = clean_title(page_title)
                if _ct and _ct != "(untitled)":
                    article.title = _ct
            if final_url and final_url != raw.url:
                article.url = final_url
                article.canonical_url = final_url
            article_id = str(article.id)
            # Scrape-only-recent (HTML listing sources): the listing row may have carried no
            # date, so VERIFY the article's true date from the fetched PAGE, then drop it if it
            # isn't within the source's recency window. RSS/Google-News (source_id NULL) and the
            # query-API connectors (CT.gov/PubMed/SEC/openFDA) are exempt — already dated/filtered.
            if article.source_id is not None:
                from datetime import timezone as _tz
                from app.filtering import (
                    is_curated_source,
                    is_stale_for_source,
                    log_filter_drop,
                )
                from app.materiality import (
                    is_trusted_kol_publisher,
                    is_trusted_regulatory_source,
                )
                from app.models.article import ArticleStatus
                if src is not None and not is_api:
                    page_date = result.get("date") if result else None
                    if article.published_at is None and page_date is not None:
                        if page_date.tzinfo is None:
                            page_date = page_date.replace(tzinfo=_tz.utc)
                        article.published_at = page_date
                    # Trusted KOL publishers carry evergreen analysis and often-undated listing
                    # rows — give them a long recency window and never drop merely for being
                    # undated, so KOL interviews aren't purged by the ~24h news window.
                    _trusted = is_trusted_kol_publisher(article.url, article.publisher)
                    # Official agency pages — an FDA warning-letter row, a CHMP/PRAC agenda,
                    # an EC decision — very often carry no machine-readable date, so this
                    # gate was silently discarding exactly the authoritative documents the
                    # feeds exist to catch. The LLM relevance gate already carves regulators
                    # out for the same reason (enrich_tasks); this one never did.
                    #
                    # Deliberately NARROW in two ways. It requires ``result`` — a failed
                    # fetch and a bot-block/interstitial both leave it None (set above), and
                    # such a page is undated for a reason that has nothing to do with the
                    # publisher, so admitting it would import Cloudflare challenge pages as
                    # articles. And it rescues ONLY the undated case: a regulator page that
                    # IS dated and outside the window is genuinely old news, so the stale
                    # drop still applies and the recency window is left untouched.
                    _trusted_reg = bool(result) and is_trusted_regulatory_source(
                        article.url, article.publisher
                    )
                    # Client-curated sources, same shape as the regulator carve-out above and
                    # narrow in the same way: it requires ``result``, so a bot-block or a failed
                    # fetch (both leave it None) is still dropped rather than imported as an
                    # article, and it rescues ONLY the undated case — a curated page that IS
                    # dated and outside its window is genuinely old news and still goes.
                    _curated = bool(result) and is_curated_source(src.crawl_batch_group)
                    _undated_drop = (
                        article.published_at is None
                        and not _trusted and not _trusted_reg and not _curated
                    )
                    # The dated half now lives in ``is_stale_for_source`` (it folds in the
                    # per-source window and the trusted-KOL widening) so ``enrich_article``
                    # can re-apply the IDENTICAL verdict and never re-admit what we drop here.
                    _stale_drop = is_stale_for_source(
                        article.published_at, src.scrapegraph_config,
                        article.url, article.publisher,
                    )
                    if _undated_drop or _stale_drop:
                        article.status = ArticleStatus.filtered_out
                        log_filter_drop(
                            db, article.id,
                            "undated" if _undated_drop else "stale",
                        )
                        article_id = None   # stale/undatable -> don't enrich; never reaches a feed
        db.commit()

    if article_id is not None:
        enrich_article.delay(article_id)
    return {
        "raw_doc_id": raw_doc_id,
        "outcome": outcome,
        "word_count": words,
        "article_id": article_id,
    }


@celery_app.task(name="workers.crawl_tasks.check_source_health")
def check_source_health() -> dict:
    """Hourly sweep: flag stale sources and recover ones that have caught up.

    A source is considered stale if it has not succeeded within three crawl
    intervals; repeated failures escalate it to ``failed``.
    """
    now = datetime.now(timezone.utc)
    degraded = 0
    failed = 0

    with SessionLocal() as db:
        sources = (
            db.execute(select(Source).where(Source.status != SourceStatus.paused))
            .scalars()
            .all()
        )
        for source in sources:
            interval = timedelta(minutes=source.crawl_frequency_minutes or 60)
            stale_after = now - interval * 3

            if source.last_success_at is None or source.last_success_at < stale_after:
                if source.consecutive_failures >= 5:
                    if source.status != SourceStatus.failed:
                        source.status = SourceStatus.failed
                        failed += 1
                elif source.status == SourceStatus.active:
                    source.status = SourceStatus.degraded
                    degraded += 1
        db.commit()

    logger.info("Source health sweep: degraded=%s failed=%s", degraded, failed)
    return {"checked_at": now.isoformat(), "degraded": degraded, "failed": failed}

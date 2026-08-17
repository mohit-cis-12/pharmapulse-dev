"""RSS / Atom feed spider.

Most of the 1000 sources expose a feed, so this is the highest-volume crawl
path. ``run_rss_crawl`` is the synchronous entrypoint Celery's crawl_source
task calls — it fetches the feed, performs URL-level dedup and persists
RawDocument rows (raw HTML goes to S3, never the DB).
"""
from __future__ import annotations

import html
import logging
import re
import warnings
from datetime import datetime, timezone

import httpx
from bs4 import BeautifulSoup, MarkupResemblesLocatorWarning

# A short headline can look like a bare URL to BeautifulSoup; the resulting
# MarkupResemblesLocatorWarning is spurious for our title/description cleaning.
warnings.filterwarnings("ignore", category=MarkupResemblesLocatorWarning)

from app.config import settings
from app.database import SessionLocal
from app.models.document import (
    ExtractionMethod,
    ExtractionStatus,
    RawDocument,
)
from crawler.pacing import human_pause, maybe_macro_pause, pick_user_agent
from crawler.spiders.base_spider import BaseSpider, content_hash, url_hash
from crawler.stealth_fetcher import proxy_url_for_requests

logger = logging.getLogger(__name__)


def strip_html(raw: str) -> str:
    """Reduce feed HTML to clean plain text.

    Feed ``<description>`` payloads arrive as HTML — and FreshRSS-relayed feeds
    are often double-escaped (``&lt;p&gt;`` instead of ``<p>``). Left as-is the
    markup breaks multi-word keyword matching in Stage A and pollutes the text
    the LLM reads. This unescapes (up to twice), strips tags and collapses
    whitespace.
    """
    if not raw:
        return ""
    text = raw
    for _ in range(2):
        if "&lt;" in text or "&gt;" in text or "&amp;" in text:
            text = html.unescape(text)
        else:
            break
    text = BeautifulSoup(text, "html.parser").get_text(separator=" ")
    return " ".join(text.split()).strip()


# Un-rendered client-side templates that some publisher feeds leak into the
# <title> (e.g. Angular's "{{'2026-06-05T…' | dateFormatFilter}} Real Headline").
_TEMPLATE_EXPR = re.compile(r"\{\{.*?\}\}")
# CDATA wrappers leak into titles when a publisher's RSS/JSON payload is scraped
# verbatim (OncLive's headlines arrive as "<![CDATA[Dr Geyer on the FDA Approval…]]>").
# Handle both the ASCII form and the full-width "＜![CDATA[…]]＞" variant that
# JS-rendered listing DOMs emit. Unwrap to the inner text.
_CDATA_EXPR = re.compile(r"[<＜]!\[CDATA\[(.*?)\]\][>＞]", re.DOTALL)


def clean_title(raw: str) -> str:
    """Strip HTML, unwrap CDATA and remove leaked template expressions from a title.

    Unwraps ``<![CDATA[ … ]]>`` (and the full-width ``＜![CDATA[ … ]]＞``) sections so
    an OncLive-style headline is not stored/displayed with the CDATA markers; removes
    ``{{ … }}`` mustache/Angular expressions (a publisher-feed bug that otherwise shows
    raw markup like ``{{'…' | dateFormatFilter}}`` as the headline); collapses the
    leftover whitespace. Returns ``"(untitled)"`` if nothing usable remains.
    """
    text = _CDATA_EXPR.sub(r"\1", raw or "")
    text = strip_html(text)
    text = _TEMPLATE_EXPR.sub(" ", text)
    text = " ".join(text.split()).strip(" -–—|")
    return text or "(untitled)"


class RSSSpider(BaseSpider):
    """Scrapy spider variant for feed-based sources (used under the Scrapy engine)."""

    name = "rss"

    def parse(self, response, **kwargs):  # pragma: no cover - Scrapy path
        import feedparser

        feed = feedparser.parse(response.text)
        for entry in feed.entries:
            yield {
                "url": entry.get("link"),
                "title": entry.get("title"),
                "summary": entry.get("summary", ""),
                "published": entry.get("published"),
            }


def run_rss_crawl(source) -> dict:
    """Fetch and ingest a source's RSS/Atom feed.

    Returns a dict of URL counts consumed by the crawl_source Celery task.
    New RawDocument ids are returned so the caller can fan them into Stage A.
    """
    import feedparser

    counts = {
        "urls_found": 0,
        "urls_new": 0,
        "urls_duplicate": 0,
        "bytes_downloaded": 0,
        "proxy_used": False,
        "new_raw_doc_ids": [],
    }

    # Tier-3 bandwidth is metered and opt-in per source. `proxy_url_for_requests` also rejects a
    # placeholder endpoint and carries the credentials, neither of which reading
    # `settings.proxy_pool_url` here did. `proxy_used` is set from what we ACTUALLY got back,
    # not from what we intended — it used to be set before the fetch, so it reported a proxy
    # that may never have been reached.
    proxies = proxy_url_for_requests() if source.requires_proxy else None
    counts["proxy_used"] = proxies is not None

    timeout = settings.default_request_timeout
    # Realistic browser UA per request — many news sites 403 anything that
    # looks like a bot. Per-source custom_headers (set by the operator) wins.
    headers = source.custom_headers or {
        "User-Agent": pick_user_agent(),
        "Accept": "application/rss+xml,application/xml,text/xml,*/*",
        "Accept-Language": "en-US,en;q=0.9",
    }

    # Space concurrent crawl_source tasks so the worker pool doesn't fire 16
    # simultaneous fetches the moment dispatch_crawl_batch fans out.
    human_pause()
    maybe_macro_pause(scope="publisher")

    try:
        # httpx 0.28 removed the `proxies=` kwarg and the top-level get() never
        # accepted a proxy — route through a Client(proxy=...) only when one is
        # configured, otherwise use the simple convenience call.
        if proxies:
            with httpx.Client(
                proxy=proxies, timeout=timeout, follow_redirects=True
            ) as client:
                resp = client.get(source.url, headers=headers)
        else:
            resp = httpx.get(
                source.url, headers=headers, timeout=timeout, follow_redirects=True
            )
        counts["bytes_downloaded"] = len(resp.content)
        feed = feedparser.parse(resp.text)
    except Exception as exc:  # noqa: BLE001
        logger.exception("RSS fetch failed for %s", source.url)
        raise RuntimeError(f"RSS fetch failed: {exc}") from exc

    entries = feed.entries or []
    counts["urls_found"] = len(entries)

    with SessionLocal() as db:
        for entry in entries:
            link = entry.get("link")
            if not link:
                continue
            uh = url_hash(link)

            # URL-level dedup — the first of the three dedup tiers.
            exists = (
                db.query(RawDocument.id).filter(RawDocument.url_hash == uh).first()
            )
            if exists:
                counts["urls_duplicate"] += 1
                continue

            # Strip HTML so keyword matching and the LLM see clean text.
            summary = (
                strip_html(entry.get("summary", ""))
                or strip_html(entry.get("title", ""))
            )
            raw_doc = RawDocument(
                source_id=source.id,
                url=link,
                url_hash=uh,
                extracted_text=summary,
                fetched_at=datetime.now(timezone.utc),
                http_status=getattr(resp, "status_code", None),
                content_hash=content_hash(summary),
                extraction_method=ExtractionMethod.rss,
                word_count=len(summary.split()),
                # Snippet placeholder — fetch_full_text upgrades this to the
                # whole article (or marks it failed and keeps the snippet).
                extraction_status=ExtractionStatus.pending,
            )
            db.add(raw_doc)
            db.flush()
            counts["new_raw_doc_ids"].append(str(raw_doc.id))
            counts["urls_new"] += 1

        db.commit()

    logger.info(
        "RSS crawl %s: found=%s new=%s dup=%s",
        source.url, counts["urls_found"], counts["urls_new"], counts["urls_duplicate"],
    )
    return counts

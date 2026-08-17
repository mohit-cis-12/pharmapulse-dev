"""Publisher-feed ingestion via FreshRSS (Greader API).

FreshRSS polls publisher RSS feeds (FierceBiotech, Endpoints, FDA,
ClinicalTrials.gov, etc.) on its own internal cron. This worker pulls the
unread entries via the Google Reader API at ``/api/greader.php``, filters
each entry through the active ``KeywordRule`` set for the feed, persists
matched entries as ``RawDocument`` + ``Article`` rows, and marks them read
in FreshRSS so they're not reprocessed.

This is the *primary* discovery path. The Google News flow in
``feed_fetch_tasks`` becomes supplementary — same query, different source.

Why Greader (not Fever or the FreshRSS-native API): Greader is the most
widely-implemented self-hosted feed protocol, well-documented, and uses
simple form-encoded calls — no SDK dependency.
"""
from __future__ import annotations

import logging
import random
import time
from datetime import datetime, timezone
from typing import Any
from urllib.parse import urlencode

import httpx
from sqlalchemy import select

from app.config import settings
from app.database import SessionLocal
from app.models.article import Article, ArticleStatus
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
from app.models.feed_config import KeywordRule
from app.query_builder import match_entry_to_all_feeds, match_entry_to_rules
from crawler.pacing import human_pause, maybe_macro_pause, pick_user_agent
from crawler.spiders.base_spider import content_hash, url_hash
from crawler.spiders.rss_spider import clean_title, strip_html
from workers.celery_app import celery_app

logger = logging.getLogger(__name__)

_GREADER_TIMEOUT = 20.0
# Cap how many entries we pull per fetch. FreshRSS supports up to 1000 — we
# pull from the GLOBAL unread stream (not a label-scoped one) and let our
# KeywordRule matcher pick out the items relevant to this feed_key, so the
# batch needs to be wide enough that a flood of unrelated news doesn't bury
# the few articles we actually care about.
_BATCH_SIZE = 500


class FreshRSSClient:
    """Minimal Google Reader API client for FreshRSS.

    Endpoints used:

    * ``accounts/ClientLogin`` — exchange user/password for an ``Auth`` token.
    * ``reader/api/0/token`` — get a CSRF token required for ``edit-tag``.
    * ``reader/api/0/stream/contents/user/-/state/com.google/reading-list``
      — list unread entries (we then filter to the requested label).
    * ``reader/api/0/edit-tag`` — mark entries as read.
    """

    def __init__(self, base_url: str, user: str, password: str) -> None:
        self.base_url = base_url.rstrip("/")
        self.user = user
        self.password = password
        self._auth: str | None = None
        self._csrf: str | None = None
        self._client = httpx.Client(
            timeout=_GREADER_TIMEOUT,
            headers={"User-Agent": pick_user_agent()},
        )

    def __enter__(self) -> FreshRSSClient:
        return self

    def __exit__(self, *exc_info: Any) -> None:
        self._client.close()

    def _post(self, path: str, data: dict[str, str]) -> httpx.Response:
        headers = {"Content-Type": "application/x-www-form-urlencoded"}
        if self._auth:
            headers["Authorization"] = f"GoogleLogin auth={self._auth}"
        return self._client.post(
            f"{self.base_url}/{path.lstrip('/')}", data=data, headers=headers
        )

    def _get(self, path: str, params: dict[str, str] | None = None) -> httpx.Response:
        headers: dict[str, str] = {}
        if self._auth:
            headers["Authorization"] = f"GoogleLogin auth={self._auth}"
        url = f"{self.base_url}/{path.lstrip('/')}"
        if params:
            url = f"{url}?{urlencode(params)}"
        return self._client.get(url, headers=headers)

    def login(self) -> None:
        """Exchange user/password for the ``Auth`` token."""
        resp = self._post(
            "accounts/ClientLogin",
            {"Email": self.user, "Passwd": self.password},
        )
        resp.raise_for_status()
        # Response body is line-oriented: SID=..., LSID=..., Auth=...
        for line in resp.text.splitlines():
            if line.startswith("Auth="):
                self._auth = line[len("Auth="):].strip()
                break
        if not self._auth:
            raise RuntimeError("FreshRSS login: no Auth token in response")

    def refresh_csrf(self) -> None:
        """Refresh the CSRF token used by edit-tag calls."""
        resp = self._get("reader/api/0/token")
        resp.raise_for_status()
        self._csrf = resp.text.strip()

    def unread_entries(self, label: str | None = None, count: int = _BATCH_SIZE) -> list[dict]:
        """List unread entries, optionally restricted to a feed/category label.

        ``label`` matches a FreshRSS category name (the OPML ``<outline text>``
        attribute). Pass ``None`` to read across all categories.
        """
        params = {
            "n": str(count),
            "output": "json",
            "xt": "user/-/state/com.google/read",   # exclude already-read
        }
        if label:
            stream = f"user/-/label/{label}"
        else:
            stream = "user/-/state/com.google/reading-list"
        resp = self._get(f"reader/api/0/stream/contents/{stream}", params)
        resp.raise_for_status()
        payload = resp.json()
        return payload.get("items", []) or []

    def mark_read(self, entry_ids: list[str]) -> None:
        """Mark a batch of entries as read."""
        if not entry_ids:
            return
        if not self._csrf:
            self.refresh_csrf()
        # FreshRSS accepts multiple `i=` parameters in one form-encoded body.
        # urlencode with doseq=True handles repeated keys cleanly; passing the
        # pre-encoded string via ``content=`` sidesteps httpx's form-encoding
        # auto-handling (which trips on list-of-tuples in some versions).
        pairs = [
            ("a", "user/-/state/com.google/read"),
            ("T", self._csrf or ""),
        ] + [("i", eid) for eid in entry_ids]
        encoded = urlencode(pairs)
        resp = self._client.post(
            f"{self.base_url}/reader/api/0/edit-tag",
            content=encoded,
            headers={
                "Authorization": f"GoogleLogin auth={self._auth}",
                "Content-Type": "application/x-www-form-urlencoded",
            },
        )
        resp.raise_for_status()


def _entry_link(entry: dict) -> str | None:
    """Pull the article URL out of a Greader item dict."""
    canonical = entry.get("canonical") or []
    if isinstance(canonical, list) and canonical:
        href = (canonical[0] or {}).get("href")
        if href:
            return str(href)
    alternate = entry.get("alternate") or []
    if isinstance(alternate, list) and alternate:
        href = (alternate[0] or {}).get("href")
        if href:
            return str(href)
    return None


def _entry_text(entry: dict) -> tuple[str, str]:
    """Return ``(title, summary_text)`` with HTML stripped."""
    title = clean_title(entry.get("title", ""))
    summary_html = ""
    if isinstance(entry.get("summary"), dict):
        summary_html = entry["summary"].get("content", "")
    elif isinstance(entry.get("content"), dict):
        summary_html = entry["content"].get("content", "")
    summary = strip_html(summary_html).strip()
    return title, summary


def _entry_published(entry: dict) -> datetime | None:
    ts = entry.get("published") or entry.get("crawlTimeMsec")
    if ts is None:
        return None
    try:
        # `published` is Unix seconds; `crawlTimeMsec` is milliseconds — but
        # feeds sometimes ship micro/millisecond values in the seconds field,
        # which decode to year 4400/8800. Keep dividing by 1000 while the
        # value is still in the implausible future, then sanity-check.
        ts_int = int(ts)
        ceiling = int(datetime.now(timezone.utc).timestamp()) + 48 * 3600
        for _ in range(3):
            if ts_int <= ceiling:
                break
            ts_int //= 1000
        return sanitize_published(datetime.fromtimestamp(ts_int, tz=timezone.utc))
    except (TypeError, ValueError, OSError, OverflowError):
        return None


def _entry_publisher(entry: dict) -> str | None:
    origin = entry.get("origin") or {}
    title = origin.get("title")
    if title:
        return str(title)[:512]
    return None


@celery_app.task(
    name="workers.freshrss_fetch_tasks.fetch_publisher_feed",
    bind=True,
    max_retries=3,
    retry_backoff=True,
)
def fetch_publisher_feed(self, feed_key: str) -> dict:
    """Pull unread entries from FreshRSS, keyword-match, and ingest matches.

    The Greader API is treated like any other scrape target: every request
    is paced through the human_pause helper. After a successful pass the
    matched entries are marked read so the next cron tick only sees new
    arrivals.
    """
    from workers.crawl_tasks import fetch_full_text

    feed_key = (feed_key or "").upper()
    counts: dict = {
        "feed_key": feed_key,
        "entries_seen": 0,
        "entries_matched": 0,
        "entries_duplicate": 0,
        "entries_blocked_publisher": 0,
        "entries_not_allowlisted": 0,
        "entries_excluded": 0,
        "entries_stale": 0,
        "entries_marked_read": 0,
        "new_raw_doc_ids": [],
    }

    # P2-B1: when fetch convergence is on, the single fetch_all_feeds() owns the stream —
    # the per-feed tasks self-gate to no-ops so the stream is never double-consumed.
    if settings.ingest_nm_enabled:
        logger.info("fetch_publisher_feed %s: skipped (INGEST_NM_ENABLED on)", feed_key)
        return counts

    if not settings.freshrss_api_user or not settings.freshrss_api_password:
        logger.warning(
            "fetch_publisher_feed: FRESHRSS_API_USER / FRESHRSS_API_PASSWORD "
            "are unset — skipping. Configure FreshRSS first."
        )
        return counts

    # Inter-feed initial jitter (same idea as fetch_feed).
    time.sleep(random.uniform(0, 30))

    with FreshRSSClient(
        settings.freshrss_base_url,
        settings.freshrss_api_user,
        settings.freshrss_api_password,
    ) as client:
        human_pause()
        maybe_macro_pause(scope="freshrss")
        client.login()

        human_pause()
        # Pull from the GLOBAL unread stream — the OPML categories don't
        # match our feed_key 1:1 (the bulk of relevant articles live under
        # general categories like "General Pharma News" and need to be
        # matched into MASH / AUD / ALD by their content). Only entries
        # matched by this feed_key's KeywordRule set get marked read here,
        # so entries that match a *different* feed_key remain available for
        # that feed's task to pick up.
        entries = client.unread_entries(label=None, count=_BATCH_SIZE)

        counts["entries_seen"] = len(entries)

        with SessionLocal() as db:
            rules = (
                db.execute(
                    select(KeywordRule).where(KeywordRule.feed_key == feed_key,
                                              KeywordRule.active.is_(True))
                )
                .scalars()
                .all()
            )
            # Sort high → medium → low so the first match is the most urgent.
            priority_rank = {"high": 0, "medium": 1, "low": 2}
            rules.sort(key=lambda r: priority_rank.get(r.priority or "low", 3))

            # The user-tunable filter config for this feed (include / exclude
            # keywords, blocked publishers, recency window).
            fcfg = load_filter_config(db, feed_key)

            # The global trusted-source allowlist — when enabled, only
            # articles from trusted publishers are ingested.
            allow = load_allowlist(db)

            mark_read_ids: list[str] = []

            for entry in entries:
                entry_id = entry.get("id")
                link = _entry_link(entry)
                if not entry_id or not link:
                    continue

                # Pre-filter: drop entries from blocked publishers BEFORE
                # keyword matching. Mark them read so the noise doesn't keep
                # being pulled into the 500-entry window.
                if is_blocked_publisher(link, fcfg["blocked_publishers"]):
                    counts["entries_blocked_publisher"] += 1
                    mark_read_ids.append(entry_id)
                    continue

                # Trusted-source allowlist: keep only articles from trusted
                # publishers. Mark non-trusted entries read so they stop
                # filling the unread window (safe — the allowlist is global,
                # so no other feed_key would want them either).
                if (
                    allow["enabled"]
                    and allow["patterns"]
                    and not is_allowed_publisher(
                        link, _entry_publisher(entry), allow["patterns"]
                    )
                ):
                    counts["entries_not_allowlisted"] += 1
                    mark_read_ids.append(entry_id)
                    continue

                title, summary = _entry_text(entry)
                text = f"{title} {summary}"

                # Drop noise: an exclude keyword present, or older than the
                # feed's recency window.
                if has_excluded_keyword(text, fcfg["exclude_keywords"]):
                    counts["entries_excluded"] += 1
                    mark_read_ids.append(entry_id)
                    continue
                published = _entry_published(entry)
                if is_stale(published, fcfg["recency_hours"]):
                    counts["entries_stale"] += 1
                    mark_read_ids.append(entry_id)
                    continue

                # Primary relevance: must match one of this feed's KeywordRules.
                matched = match_entry_to_rules(text, rules)
                if matched is None:
                    # No rule match — leave unread; another feed_key's task may
                    # match it on its own rules.
                    continue
                match_priority = matched.priority
                match_group = matched.group_no

                # Required-topic gate: when include keywords are set, the entry
                # must ALSO contain at least one — drops off-topic news that a
                # loose rule happened to catch (e.g. an NSCLC / heart-failure PR
                # from a broad health newswire). Mark it read so the off-topic
                # item stops filling the unread window.
                if fcfg["include_keywords"] and not has_included_keyword(
                    text, fcfg["include_keywords"]
                ):
                    counts["entries_excluded"] += 1
                    mark_read_ids.append(entry_id)
                    continue
                counts["entries_matched"] += 1

                uh = url_hash(link)
                if (
                    db.query(RawDocument.id)
                    .filter(RawDocument.url_hash == uh)
                    .first()
                ):
                    counts["entries_duplicate"] += 1
                    mark_read_ids.append(entry_id)
                    continue

                snippet = f"{title}\n\n{summary}" if summary and summary != title else title
                raw_doc = RawDocument(
                    url=link,
                    url_hash=uh,
                    extracted_text=snippet,
                    fetched_at=datetime.now(timezone.utc),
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
                    keyword_priority=match_priority,
                    keyword_group=match_group,
                    status=ArticleStatus.processing,
                )
                db.add(article)
                db.flush()
                # B3 EXPANSION (dormant flag-off): attach this single surfacing feed as a
                # keyword_rule row (the legacy per-feed task matches one feed). Flag OFF -> no-op.
                if settings.ingest_nm_expand:
                    from app.membership import attach_article_to_feeds
                    attach_article_to_feeds(db, article.id, [
                        {"feed_key": feed_key, "routing_basis": "keyword_rule", "matched_by": "freshrss",
                         "keyword_priority": match_priority, "keyword_group": match_group,
                         "matched_rule_id": matched.id}
                    ])

                counts["new_raw_doc_ids"].append(str(raw_doc.id))
                mark_read_ids.append(entry_id)

            db.commit()

        # Mark entries read in batches so a failure here doesn't leave the
        # whole batch stuck (each successful chunk shrinks the next pull).
        for chunk_start in range(0, len(mark_read_ids), 50):
            chunk = mark_read_ids[chunk_start:chunk_start + 50]
            human_pause()
            try:
                client.mark_read(chunk)
                counts["entries_marked_read"] += len(chunk)
            except Exception as exc:  # noqa: BLE001
                logger.warning(
                    "FreshRSS mark_read failed for chunk of %d (%s)",
                    len(chunk), exc,
                )

    # Priority-gated dispatch into the full-text fetcher. Skipping for "low"
    # leaves the article in the DB with its RSS snippet — the UI renders it
    # regardless.
    for raw_doc_id in counts["new_raw_doc_ids"]:
        with SessionLocal() as db:
            article = db.execute(
                select(Article).where(Article.raw_doc_id == raw_doc_id)
            ).scalar_one_or_none()
            priority = (article.keyword_priority if article else "") or "medium"
        # EVERY article gets a full-text attempt. This path used to skip 'low'/unset entirely and
        # keep only the RSS snippet, which quietly meant that marking a keyword row LOW also
        # decided the article would never be read in full. That was survivable when the band was a
        # computed triage score. It is not now: the band is the analyst's watchlist judgement, and
        # under admission-by-keyword an article without a body is judged on its HEADLINE — so the
        # keyword rules never get the text they need, the article falls through to the AI branch,
        # and the analyst's own sheet stops deciding for a third of the watchlist. The Google path
        # was fixed for this; FreshRSS was missed.
        #
        # The band now sets only the PACE, in three tiers: high fires immediately, medium waits
        # 1-10 min, and low/unset gets a wider 5-30 min window so the cohort that never used to be
        # fetched at all cannot crowd out the band an analyst actually flagged on the same lane.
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
    # tick — even when no articles passed the gates this run. channel="publisher"
    # stamps the per-channel feed_fetch_state row the dispatcher reads for the
    # publisher cadence (must be separate from the google stamp).
    with SessionLocal() as db:
        record_fetch_attempt(db, feed_key, channel="publisher")

    logger.info(
        "fetch_publisher_feed %s: seen=%s blocked=%s not_allowlisted=%s "
        "excluded=%s stale=%s matched=%s dup=%s new=%s marked_read=%s",
        feed_key,
        counts["entries_seen"],
        counts["entries_blocked_publisher"],
        counts["entries_not_allowlisted"],
        counts["entries_excluded"],
        counts["entries_stale"],
        counts["entries_matched"],
        counts["entries_duplicate"],
        len(counts["new_raw_doc_ids"]),
        counts["entries_marked_read"],
    )
    return counts


@celery_app.task(
    name="workers.freshrss_fetch_tasks.fetch_all_feeds",
    bind=True,
    max_retries=3,
    retry_backoff=True,
)
def fetch_all_feeds(self) -> dict:
    """P2-B1 fetch convergence — pull the GLOBAL unread stream ONCE and match each entry
    against the UNION of ALL enabled feeds' KeywordRule sets (replaces the 3 per-feed pulls).

    1:1 increment: writes the SAME scalar ``Article.feed_key`` the legacy staggered loop did —
    the EARLIEST-registry-order matching feed, which equals the feed whose earlier-firing Beat
    tick would have written the ``RawDocument`` first (later feeds then hit the ``url_hash``
    dedup and skip). So ``(url_hash, feed_key)`` is identical to today. Writes NO ``article_feeds``
    rows at ingest — the existing enrich PROMOTE creates the ``content_scan`` rows downstream,
    exactly as before (the keyword_rule fan-out is the later B3 expansion). Gated by
    ``INGEST_NM_ENABLED`` (off → this no-ops and the 3 per-feed tasks run = today's behavior).

    Per-feed gating (blocked/exclude/stale + include) is evaluated PER FEED, so an entry blocked
    for one feed but eligible for another is not lost (a strict improvement over the legacy
    cross-feed mark-read race; identical on shared filter configs). An entry disposed by EVERY
    feed (or not allowlisted) is marked read; a truly-unmatched-but-eligible entry is left unread
    (legacy parity)."""
    from workers.crawl_tasks import fetch_full_text

    counts: dict = {
        "feeds": [],
        "entries_seen": 0,
        "entries_matched": 0,
        "entries_duplicate": 0,
        "entries_disposed": 0,
        "entries_marked_read": 0,
        "new_raw_doc_ids": [],
    }

    # Self-gate: only the converged path runs when the flag is on (the per-feed tasks self-gate
    # OFF in that case), so the stream is never double-consumed.
    if not settings.ingest_nm_enabled:
        return {"skipped": "INGEST_NM_ENABLED off"}
    if not settings.freshrss_api_user or not settings.freshrss_api_password:
        logger.warning("fetch_all_feeds: FreshRSS creds unset — skipping.")
        return counts

    time.sleep(random.uniform(0, 30))

    with FreshRSSClient(
        settings.freshrss_base_url,
        settings.freshrss_api_user,
        settings.freshrss_api_password,
    ) as client:
        human_pause()
        maybe_macro_pause(scope="freshrss")
        client.login()
        human_pause()
        entries = client.unread_entries(label=None, count=_BATCH_SIZE)
        counts["entries_seen"] = len(entries)

        with SessionLocal() as db:
            from app.indications import get_enabled_keys

            # Registry order == Beat firing order (MASH<AUD<ALD) — the load-bearing tiebreaker
            # for the scalar feed_key winner below.
            feed_keys = [k.upper() for k in get_enabled_keys(db)]
            counts["feeds"] = feed_keys

            priority_rank = {"high": 0, "medium": 1, "low": 2}
            rules_by_feed: dict[str, list[KeywordRule]] = {}
            fcfg_by_feed: dict[str, dict] = {}
            for fk in feed_keys:
                fr = db.execute(
                    select(KeywordRule).where(KeywordRule.feed_key == fk,
                                              KeywordRule.active.is_(True))
                ).scalars().all()
                fr.sort(key=lambda r: priority_rank.get(r.priority or "low", 3))
                rules_by_feed[fk] = fr
                fcfg_by_feed[fk] = load_filter_config(db, fk)

            allow = load_allowlist(db)   # global, feed-independent (same as legacy)
            mark_read_ids: list[str] = []

            for entry in entries:
                entry_id = entry.get("id")
                link = _entry_link(entry)
                if not entry_id or not link:
                    continue

                # Global trusted-source allowlist (feed-independent) — dispose if untrusted.
                if (
                    allow["enabled"] and allow["patterns"]
                    and not is_allowed_publisher(link, _entry_publisher(entry), allow["patterns"])
                ):
                    counts["entries_disposed"] += 1
                    mark_read_ids.append(entry_id)
                    continue

                title, summary = _entry_text(entry)
                text = f"{title} {summary}"
                published = _entry_published(entry)

                # Per-feed gates: an entry stays eligible for a feed only if it passes THAT
                # feed's blocked/exclude/recency gates (legacy applied these per feed).
                eligible = [
                    fk for fk in feed_keys
                    if not is_blocked_publisher(link, fcfg_by_feed[fk]["blocked_publishers"])
                    and not has_excluded_keyword(text, fcfg_by_feed[fk]["exclude_keywords"])
                    and not is_stale(published, fcfg_by_feed[fk]["recency_hours"])
                ]
                if not eligible:
                    counts["entries_disposed"] += 1   # blocked/excluded/stale for EVERY feed
                    mark_read_ids.append(entry_id)
                    continue

                pre = match_entry_to_all_feeds(text, {fk: rules_by_feed[fk] for fk in eligible})
                # Required-topic (include) gate, per matched feed.
                matched_by_feed = {
                    fk: r for fk, r in pre.items()
                    if not fcfg_by_feed[fk]["include_keywords"]
                    or has_included_keyword(text, fcfg_by_feed[fk]["include_keywords"])
                }
                if not matched_by_feed:
                    if pre:
                        # matched a rule but failed include for all → excluded (legacy marks read)
                        counts["entries_disposed"] += 1
                        mark_read_ids.append(entry_id)
                    # else: eligible but no rule match → leave UNREAD (legacy parity)
                    continue

                # Winner = earliest registry-order matched feed == the legacy first-writer.
                winner = next(fk for fk in feed_keys if fk in matched_by_feed)
                won = matched_by_feed[winner]
                counts["entries_matched"] += 1

                uh = url_hash(link)
                if db.query(RawDocument.id).filter(RawDocument.url_hash == uh).first():
                    counts["entries_duplicate"] += 1
                    mark_read_ids.append(entry_id)
                    continue

                snippet = f"{title}\n\n{summary}" if summary and summary != title else title
                raw_doc = RawDocument(
                    url=link, url_hash=uh, extracted_text=snippet,
                    fetched_at=datetime.now(timezone.utc), content_hash=content_hash(snippet),
                    extraction_method=ExtractionMethod.rss, word_count=len(snippet.split()),
                    extraction_status=ExtractionStatus.pending,
                )
                db.add(raw_doc)
                db.flush()

                article = Article(
                    raw_doc_id=raw_doc.id, url=link, title=title,
                    publisher=_entry_publisher(entry), published_at=published,
                    scraped_at=datetime.now(timezone.utc), cleaned_text=snippet,
                    feed_key=winner,                       # scalar, == legacy first-writer
                    keyword_priority=won.priority, keyword_group=won.group_no,
                    status=ArticleStatus.processing,
                )
                db.add(article)
                db.flush()
                # B3 EXPANSION (dormant flag-off): attach the article to ALL feeds it matched as
                # keyword_rule rows on the authoritative article_feeds plane — so it becomes a
                # member of every surfacing feed, not just the scalar winner. Same txn as the flush.
                # The enrich PROMOTE later DELETEs only content_scan rows, so these survive, and the
                # end-of-enrich DERIVE (feed_keys_for, FULL plane) unions them into content_indications.
                # Per-feed provenance: each row records ITS feed's matched rule (the scalar Article
                # columns keep the winner). Flag OFF -> no attach -> NO article_feeds rows at ingest
                # (byte-identical; gate (A)≡(B) probe stays 0; enrich PROMOTE makes content_scan rows
                # exactly as legacy — the keyword_rule fan-out is the B3/B4 expansion).
                if settings.ingest_nm_expand:
                    from app.membership import attach_article_to_feeds
                    attach_article_to_feeds(db, article.id, [
                        {"feed_key": fk, "routing_basis": "keyword_rule", "matched_by": "freshrss",
                         "keyword_priority": r.priority, "keyword_group": r.group_no,
                         "matched_rule_id": r.id}
                        for fk, r in matched_by_feed.items()
                    ])
                counts["new_raw_doc_ids"].append(str(raw_doc.id))
                mark_read_ids.append(entry_id)

            db.commit()

        for chunk_start in range(0, len(mark_read_ids), 50):
            chunk = mark_read_ids[chunk_start:chunk_start + 50]
            human_pause()
            try:
                client.mark_read(chunk)
                counts["entries_marked_read"] += len(chunk)
            except Exception as exc:  # noqa: BLE001
                logger.warning("FreshRSS mark_read failed for chunk of %d (%s)", len(chunk), exc)

    # Priority-gated dispatch — identical to fetch_publisher_feed.
    for raw_doc_id in counts["new_raw_doc_ids"]:
        with SessionLocal() as db:
            article = db.execute(
                select(Article).where(Article.raw_doc_id == raw_doc_id)
            ).scalar_one_or_none()
            priority = (article.keyword_priority if article else "") or "medium"
        if priority == "high":
            fetch_full_text.delay(raw_doc_id)
        elif priority == "medium":
            fetch_full_text.apply_async(
                (raw_doc_id,), countdown=random.randint(60, 600), queue="crawl_low",
            )

    with SessionLocal() as db:
        for fk in counts["feeds"]:
            # Converged path is the publisher (FreshRSS) stream → stamp the
            # publisher channel so its per-channel cadence advances.
            record_fetch_attempt(db, fk, channel="publisher")

    logger.info(
        "fetch_all_feeds: feeds=%s seen=%s matched=%s dup=%s disposed=%s new=%s marked_read=%s",
        counts["feeds"], counts["entries_seen"], counts["entries_matched"],
        counts["entries_duplicate"], counts["entries_disposed"],
        len(counts["new_raw_doc_ids"]), counts["entries_marked_read"],
    )
    return counts

"""Celery tasks for authoritative regulatory catalysts (slice 4.2).

* ``sync_fda_adcomm`` — scrape the FDA Advisory Committee calendar and upsert
  each upcoming meeting as a confirmed ``fda``-source catalyst via
  ``app.catalyst_precedence.apply_authoritative`` (which also runs the
  precedence pass: lower-rank ct_gov/corpus_llm duplicates get superseded).

The FDA page is plain HTML behind Akamai bot detection (plain httpx gets the
``abuse-detection-apology`` page), so fetching goes through the crawl stack's
``stealth_fetch`` (curl_cffi Chrome fingerprint, browser escalation) and the
parse is a tolerant BeautifulSoup walk over the calendar's meeting links:
every step is best-effort and the whole task is wrapped so a site redesign or
network outage degrades to ``{'ok': False, 'error': ...}`` — it must never
crash the beat.

Scheduled weekly (Mon 05:55 UTC) from ``workers.celery_app``; also callable
on-demand via ``POST /catalysts/sync-adcomm`` (admin), which reuses
``run_adcomm_sync`` with the request's session.
"""
from __future__ import annotations

import logging
import re
from datetime import date
from urllib.parse import urljoin

from workers.celery_app import celery_app

logger = logging.getLogger(__name__)

CALENDAR_URL = "https://www.fda.gov/advisory-committees/advisory-committee-calendar"

_TIMEOUT = 30.0
# httpx-fallback headers (only used if scrapling is unavailable — fda.gov's
# Akamai layer flags the httpx TLS fingerprint regardless of UA, so the real
# fetch path is crawler.stealth_fetcher).
_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml",
    "Accept-Language": "en-US,en;q=0.9",
}

_MONTHS = {
    "january": 1, "february": 2, "march": 3, "april": 4, "may": 5, "june": 6,
    "july": 7, "august": 8, "september": 9, "october": 10, "november": 11,
    "december": 12,
}
# "June 25, 2026" / "June 25 2026" anywhere in a title or row.
_DATE_RE = re.compile(
    r"(january|february|march|april|may|june|july|august|september|october|"
    r"november|december)\s+(\d{1,2}),?\s+(\d{4})",
    re.IGNORECASE,
)
# Meeting-page slugs end in MMDDYYYY, e.g. ...-announcement-06252026.
_SLUG_DATE_RE = re.compile(r"(\d{2})(\d{2})(\d{4})/?$")
# "Meeting of the Oncologic Drugs Advisory Committee" → the committee name —
# the best company-ish subject the calendar listing offers.
_COMMITTEE_RE = re.compile(r"meeting of the (.+?(?:committee|panel))", re.IGNORECASE)
_LEADING_DATE_RE = re.compile(r"^\s*\w+\s+\d{1,2},?\s+\d{4}\s*[:\-–]\s*", re.IGNORECASE)
_ANNOUNCEMENT_RE = re.compile(r"\s*meeting announcement.*$", re.IGNORECASE)


def _parse_date(text: str, href: str) -> date | None:
    """Best-effort meeting date: 'Month DD, YYYY' in the text, else the
    MMDDYYYY tail of the meeting-page slug. None when neither parses."""
    m = _DATE_RE.search(text or "")
    if m:
        try:
            return date(int(m.group(3)), _MONTHS[m.group(1).lower()], int(m.group(2)))
        except ValueError:
            pass
    m = _SLUG_DATE_RE.search(href or "")
    if m:
        try:
            return date(int(m.group(3)), int(m.group(1)), int(m.group(2)))
        except ValueError:
            pass
    return None


def _parse_committee(title: str) -> str:
    """Best-effort subject from a meeting title: the committee name when the
    'Meeting of the X Committee' phrasing matches, else the title with the
    leading date and trailing 'Meeting Announcement' boilerplate stripped,
    else the full title — apply_authoritative keys on whatever this returns."""
    m = _COMMITTEE_RE.search(title or "")
    if m:
        return m.group(1).strip()
    cleaned = _ANNOUNCEMENT_RE.sub("", _LEADING_DATE_RE.sub("", title or "")).strip()
    return cleaned or (title or "").strip()


def parse_adcomm_meetings(html: str) -> list[dict]:
    """Tolerant parse of the AdComm calendar HTML → meeting dicts.

    Walks every anchor into an individual meeting page
    (``.../advisory-committee-calendar/<slug>``), pulls a date from the link
    text / surrounding row / slug, and a committee subject from the title.
    Returns ``[{event_date, company, title, url}]`` — upcoming and past alike;
    the sync filters. Never raises on a malformed row, just skips it.
    """
    from bs4 import BeautifulSoup  # beautifulsoup4 is a pinned requirement

    soup = BeautifulSoup(html or "", "html.parser")
    meetings: list[dict] = []
    seen: set[str] = set()
    for a in soup.find_all("a", href=True):
        try:
            href = a["href"]
            if "advisory-committee-calendar/" not in href:
                continue
            title = a.get_text(" ", strip=True)
            if len(title) < 15:  # pager arrows, "read more" stubs
                continue
            row_text = title
            if a.parent is not None:
                row_text = a.parent.get_text(" ", strip=True) or title
            event_date = _parse_date(title, href) or _parse_date(row_text, href)
            if event_date is None:
                continue
            url = urljoin(CALENDAR_URL, href)
            if url in seen:
                continue
            seen.add(url)
            meetings.append(
                {
                    "event_date": event_date,
                    "company": _parse_committee(title),
                    "title": title[:500],
                    "url": url,
                }
            )
        except Exception:  # noqa: BLE001 — one bad row must not kill the sweep
            continue
    return meetings


def _fetch_calendar_html() -> str:
    """The calendar HTML via the crawl stack's stealth fetcher — fda.gov sits
    behind Akamai bot detection that 404s plain httpx onto an
    ``abuse-detection-apology`` page, and the meeting list itself is a Drupal
    datatable rendered client-side (the plain-HTTP tier 200s with an empty JS
    shell), so the stealth *browser* tier is forced — the same known-JS-source
    pattern the listing crawls use. Falls back to plain httpx only when
    scrapling isn't installed. Raises on failure; the caller catches."""
    try:
        from crawler.stealth_fetcher import stealth_fetch
    except ImportError:
        import httpx

        resp = httpx.get(
            CALENDAR_URL, headers=_HEADERS, timeout=_TIMEOUT, follow_redirects=True
        )
        resp.raise_for_status()
        return resp.text
    result = stealth_fetch(CALENDAR_URL, force_browser=True)
    if not result.ok:
        raise RuntimeError(
            f"stealth fetch failed: status={result.status} tier={result.tier} "
            f"blocked={result.blocked} error={result.error}"
        )
    return result.html


def run_adcomm_sync(db) -> dict:
    """Fetch + parse the FDA AdComm calendar and upsert confirmed catalysts.

    Shared by the weekly beat task and the admin endpoint. Never raises:
    network/parse failure returns ``{'ok': False, 'error': ...}`` with a
    warning logged. Each upcoming meeting becomes an ``adcomm`` catalyst keyed
    on its committee subject; same-subject duplicates within one sweep keep
    the earliest upcoming meeting (the dedup_key is per (type, company, asset),
    so one authoritative row per committee).
    """
    from sqlalchemy import func, select

    from app.catalyst_precedence import _norm, apply_authoritative
    from app.models.intelligence import Catalyst

    try:
        meetings = parse_adcomm_meetings(_fetch_calendar_html())
    except Exception as exc:  # noqa: BLE001 — never crash the beat
        logger.warning("sync_fda_adcomm: fetch/parse failed: %s", exc)
        return {"ok": False, "error": str(exc)[:500]}

    today = date.today()
    upserted = 0
    superseded = 0
    skipped_past = 0
    skipped_dup = 0
    subjects_seen: set[str] = set()
    for m in sorted(meetings, key=lambda x: x["event_date"]):
        try:
            if m["event_date"] < today:
                skipped_past += 1
                continue
            subject = _norm(m["company"])
            if subject in subjects_seen:
                skipped_dup += 1  # second upcoming meeting of the same committee
                continue
            subjects_seen.add(subject)
            cat = apply_authoritative(
                db,
                catalyst_type="adcomm",
                company=m["company"],
                asset=None,
                event_date=m["event_date"],
                title=m["title"],
                url=m["url"],
            )
            upserted += 1
            superseded += db.execute(
                select(func.count()).select_from(Catalyst).where(
                    Catalyst.superseded_by == cat.id
                )
            ).scalar_one()
        except Exception as exc:  # noqa: BLE001 — one meeting must not kill the rest
            logger.warning("sync_fda_adcomm: upsert failed for %r: %s", m.get("title"), exc)
            db.rollback()
    result = {
        "ok": True,
        "meetings_found": len(meetings),
        "upserted": upserted,
        "superseded_total": superseded,
        "skipped_past": skipped_past,
        "skipped_duplicate_subject": skipped_dup,
    }
    logger.info("sync_fda_adcomm done: %s", result)
    return result


@celery_app.task(name="workers.regulatory_tasks.sync_fda_adcomm")
def sync_fda_adcomm() -> dict:
    """Weekly authoritative AdComm ingest (P076-S006 MVP)."""
    try:
        from app.database import SessionLocal

        with SessionLocal() as db:
            return run_adcomm_sync(db)
    except Exception as exc:  # noqa: BLE001 — the beat must survive anything
        logger.warning("sync_fda_adcomm: task failed: %s", exc)
        return {"ok": False, "error": str(exc)[:500]}

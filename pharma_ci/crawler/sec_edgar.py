"""SEC EDGAR ingestion — recent filings via the full-text search API.

A source whose URL points at sec.gov / efts.sec.gov is routed here. We read the
``q`` (search terms) and ``forms`` (default 8-K) from the source URL, query the
public full-text search index for the recency window, and turn each filing into
a candidate article. SEC mandates a descriptive User-Agent.

The query is the topic gate (like ClinicalTrials.gov), so the per-feed include
keywords are skipped for SEC sources.
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs, urlparse

import httpx

logger = logging.getLogger(__name__)
_TIMEOUT = 25.0
_FTS = "https://efts.sec.gov/LATEST/search-index"
_HEADERS = {
    "User-Agent": "CI Scientists research admin@ciscientists.local",
    "Accept": "application/json",
}


def is_sec_url(url: str) -> bool:
    try:
        return "sec.gov" in (urlparse(url).hostname or "").lower()
    except Exception:  # noqa: BLE001
        return False


def fetch_sec_edgar(url: str, recency_hours: int = 336, max_results: int = 40) -> list[dict]:
    """Query SEC EDGAR full-text search. Returns ``[{url,title,published,body}]``."""
    qs = parse_qs(urlparse(url).query)
    q = (qs.get("q", [""])[0] or "").strip()
    forms = (qs.get("forms", ["8-K"])[0] or "8-K").strip()
    days = max(1, recency_hours // 24)
    startdt = (datetime.now(timezone.utc) - timedelta(days=days)).strftime("%Y-%m-%d")
    enddt = datetime.now(timezone.utc).strftime("%Y-%m-%d")

    # SEC FTS requires dateRange=custom when startdt/enddt are supplied, and
    # rejects a bare q (no forms) with a 500 — so always send forms + dateRange.
    params = {"forms": forms, "dateRange": "custom", "startdt": startdt, "enddt": enddt}
    if q:
        params["q"] = q
    try:
        resp = httpx.get(_FTS, params=params, timeout=_TIMEOUT, headers=_HEADERS)
        resp.raise_for_status()
        data = resp.json()
    except Exception as exc:  # noqa: BLE001
        logger.warning("SEC EDGAR fetch failed: %s", exc)
        return []

    out: list[dict] = []
    for hit in (data.get("hits", {}).get("hits", []) or [])[:max_results]:
        src = hit.get("_source", {}) or {}
        names = src.get("display_names") or []
        company = names[0] if names else "SEC filer"
        form = src.get("file_type") or src.get("root_form") or forms
        fdate = src.get("file_date") or ""
        published = None
        if fdate:
            try:
                published = datetime.strptime(fdate[:10], "%Y-%m-%d").replace(tzinfo=timezone.utc)
            except ValueError:
                pass
        # _id is "ACCESSION:PRIMARYDOC"; build the canonical filing URL.
        raw_id = hit.get("_id", "") or ""
        accession, _, doc = raw_id.partition(":")
        ciks = src.get("ciks") or []
        link = None
        if ciks and accession:
            cik = str(ciks[0]).lstrip("0") or str(ciks[0])
            acc_nodash = accession.replace("-", "")
            link = f"https://www.sec.gov/Archives/edgar/data/{cik}/{acc_nodash}/{doc or ''}".rstrip("/")
        if not link:
            link = f"https://www.sec.gov/cgi-bin/srqsb?text={q}&accession={accession}"
        out.append({
            "url": link,
            "title": f"[{form}] {company} — {fdate}".strip().rstrip("—").strip(),
            "published": published,
            "body": f"SEC {form} filing by {company} on {fdate}.",
        })
    logger.info("SEC EDGAR: %s filings for q=%r forms=%s", len(out), q, forms)
    return out

"""ClinicalTrials.gov ingestion via the public v2 REST API.

Your bookmarks include many ``clinicaltrials.gov/search?...`` URLs. That search
page is a React SPA — scraping it is brittle. Instead we read the same query
through the official **v2 API** (``/api/v2/studies``), which is fast, JSON, and
never bot-blocked. The crawler detects a clinicaltrials.gov source and routes it
here; each recently-updated study becomes a candidate "article" that flows through
the normal dedup → filter → enrich → feed pipeline.

We translate the bookmark's query params (``term``/``cond``/``intr``/``spons``)
into the API's ``query.*`` params, sort by most-recently-updated, and keep only
studies updated inside the recency window — turning a static bookmark into a live
"new trial activity" monitor.
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs, urlparse

import httpx

logger = logging.getLogger(__name__)

_API = "https://clinicaltrials.gov/api/v2/studies"
_TIMEOUT = 25.0
# Bookmark query-param -> API query-param.
_PARAM_MAP = {
    "term": "query.term",
    "cond": "query.cond",
    "intr": "query.intr",
    "spons": "query.spons",
    "titles": "query.titles",
}


def is_clinicaltrials_url(url: str) -> bool:
    """True for any clinicaltrials.gov URL (search page or study link)."""
    try:
        return "clinicaltrials.gov" in (urlparse(url).hostname or "").lower()
    except Exception:  # noqa: BLE001
        return False


def fetch_recent_trials(
    search_url: str, recency_hours: int = 72, max_results: int = 50
) -> list[dict]:
    """Return studies matching the bookmark's query, updated within the window.

    Each item: ``{url, title, published}`` where ``url`` is the canonical study
    page, ``title`` is ``[STATUS] Brief Title``, and ``published`` is the last
    update-posted date. Raises on a hard API failure so the caller can mark the
    source degraded.
    """
    qs = parse_qs(urlparse(search_url).query)
    params: dict[str, str] = {
        "sort": "LastUpdatePostDate:desc",
        "pageSize": str(max_results),
        "countTotal": "false",
    }
    for src_key, api_key in _PARAM_MAP.items():
        if qs.get(src_key):
            params[api_key] = qs[src_key][0]
    # If the bookmark carried no query at all, fall back to its condition text.
    if not any(k.startswith("query.") for k in params):
        if qs.get("cond"):
            params["query.cond"] = qs["cond"][0]

    # Server-side recency filter on LastUpdatePostDate — the heart of the monitor.
    cutoff = (datetime.now(timezone.utc) - timedelta(hours=recency_hours)).strftime(
        "%Y-%m-%d"
    )
    params["filter.advanced"] = f"AREA[LastUpdatePostDate]RANGE[{cutoff},MAX]"

    resp = httpx.get(
        _API, params=params, timeout=_TIMEOUT, headers={"Accept": "application/json"}
    )
    resp.raise_for_status()
    data = resp.json()

    out: list[dict] = []
    for study in data.get("studies", []) or []:
        proto = study.get("protocolSection", {})
        ident = proto.get("identificationModule", {})
        status_mod = proto.get("statusModule", {})
        nct = ident.get("nctId")
        if not nct:
            continue
        title = ident.get("briefTitle") or ident.get("officialTitle") or nct
        overall = status_mod.get("overallStatus") or ""
        date_str = (status_mod.get("lastUpdatePostDateStruct") or {}).get("date")
        published = None
        if date_str:
            try:
                published = datetime.strptime(date_str[:10], "%Y-%m-%d").replace(
                    tzinfo=timezone.utc
                )
            except ValueError:
                pass
        out.append(
            {
                "url": f"https://clinicaltrials.gov/study/{nct}",
                "title": f"[{overall}] {title}" if overall else title,
                "published": published,
            }
        )
    logger.info("ct.gov: %s recent studies for %s", len(out), search_url)
    return out

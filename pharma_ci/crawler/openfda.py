"""openFDA ingestion — drug enforcement (recalls) via the public API.

openFDA (api.fda.gov) is a high-trust regulator source with no key and no
bot-block. A source whose URL points at an api.fda.gov endpoint is routed here
(like ClinicalTrials.gov): we add a recency window on the right date field,
sort newest-first, and turn each result into a candidate article that flows
through the normal dedup → filter → enrich pipeline. The per-feed include
keywords still apply, so only recalls touching tracked drugs/companies pass.
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs, urlparse

import httpx

logger = logging.getLogger(__name__)
_TIMEOUT = 25.0


def is_openfda_url(url: str) -> bool:
    try:
        return "api.fda.gov" in (urlparse(url).hostname or "").lower()
    except Exception:  # noqa: BLE001
        return False


def fetch_openfda(url: str, recency_hours: int = 168, max_results: int = 50) -> list[dict]:
    """Query an openFDA endpoint for recent items. Returns ``[{url,title,published,body}]``."""
    parsed = urlparse(url)
    endpoint = f"https://{parsed.hostname}{parsed.path}"
    qs = parse_qs(parsed.query)
    base_search = qs.get("search", [""])[0].strip()

    date_field = "report_date" if "enforcement" in parsed.path else "effective_time"
    days = max(1, recency_hours // 24) + 1
    start = (datetime.now(timezone.utc) - timedelta(days=days)).strftime("%Y%m%d")
    end = datetime.now(timezone.utc).strftime("%Y%m%d")
    date_clause = f"{date_field}:[{start} TO {end}]"
    search = f"{base_search} AND {date_clause}" if base_search else date_clause

    params = {"search": search, "sort": f"{date_field}:desc", "limit": str(max_results)}
    try:
        resp = httpx.get(endpoint, params=params, timeout=_TIMEOUT,
                         headers={"Accept": "application/json"})
    except Exception as exc:  # noqa: BLE001
        logger.warning("openFDA fetch failed: %s", exc)
        return []
    if resp.status_code == 404:  # openFDA: no matches in window
        return []
    resp.raise_for_status()
    data = resp.json()

    out: list[dict] = []
    for r in data.get("results", []) or []:
        recall_no = r.get("recall_number") or ""
        firm = (r.get("recalling_firm") or "").strip()
        product = (r.get("product_description") or "").strip()[:140]
        reason = (r.get("reason_for_recall") or "").strip()[:300]
        cls = r.get("classification") or ""
        rd = r.get("report_date") or ""
        published = None
        if rd and len(rd) == 8:
            try:
                published = datetime.strptime(rd, "%Y%m%d").replace(tzinfo=timezone.utc)
            except ValueError:
                pass
        title = f"[FDA Recall {cls}] {firm}: {product}".strip().rstrip(":")
        link = (
            f"{endpoint}?search=recall_number:%22{recall_no}%22"
            if recall_no else f"{endpoint}?search={search}"
        )
        out.append({
            "url": link,
            "title": title or "FDA drug enforcement report",
            "published": published,
            "body": f"{product}\n\nReason: {reason}\nFirm: {firm}\nClassification: {cls}",
        })
    logger.info("openFDA: %s recent items for %s", len(out), endpoint)
    return out

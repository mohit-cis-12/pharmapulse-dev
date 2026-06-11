"""EU CTIS public-search adapter (slice 4.1 — D11 P075-S001 MVP).

The EU Clinical Trials Information System exposes an unauthenticated JSON search
at ``POST https://euclinicaltrials.eu/ctis-public-api/search``. The request body
is ``{pagination:{page,size}, searchCriteria:{containAll:<text>}}`` and the
response is ``{pagination:{totalRecords,totalPages,nextPage,…}, data:[ {ctNumber,
ctTitle, ctStatus, sponsor, …}, … ]}`` (verified live 2026-06: a "steatohepatitis"
search returns 35 records across 18 pages).

``fetch`` pages until ``limit`` records or the last page, normalizes each record,
and — per the registry resilience contract — NEVER raises: any network error,
non-2xx status, or unexpected shape degrades to ``[]`` with a logged warning.

CTIS list records carry no NCT cross-ref field, so the only secondary ids we can
harvest are NCT numbers that happen to appear in free-text (title etc.); the
regex sweep in ``workers.registries.extract_ncts`` handles that.
"""
from __future__ import annotations

import logging

import httpx

from workers.registries import extract_ncts

logger = logging.getLogger(__name__)

SEARCH_URL = "https://euclinicaltrials.eu/ctis-public-api/search"
PAGE_SIZE = 50
_TIMEOUT = 30.0
_HEADERS = {
    "Content-Type": "application/json",
    "Accept": "application/json",
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"
    ),
}

# CTIS overall-trial-status numeric codes → best-effort label. The public API
# returns ``ctStatus`` as an int; this mapping mirrors the portal's status
# filter and is best-effort (unknown codes fall through to ``status:<n>`` rather
# than a fabricated label).
_STATUS = {
    1: "Under evaluation",
    2: "Authorised",
    3: "Ongoing, recruiting",
    4: "Ongoing, recruitment ended",
    5: "Temporarily halted",
    6: "Suspended",
    7: "Revoked",
    8: "Ended",
    9: "Not authorised",
}

# Fields kept in ``raw`` — the searchable identity/provenance bits, never the
# multi-kilobyte endPoint / primaryEndPoint blobs.
_RAW_KEYS = (
    "ctNumber", "ctStatus", "ctTitle", "shortTitle", "conditions",
    "trialCountries", "decisionDateOverall", "therapeuticAreas", "sponsor",
    "sponsorType", "trialPhase", "totalNumberEnrolled", "lastUpdated",
)


def _status_label(raw_status: object) -> str | None:
    if raw_status is None or raw_status == "":
        return None
    try:
        return _STATUS.get(int(raw_status), f"status:{raw_status}")
    except (TypeError, ValueError):
        return str(raw_status)[:64]


def _normalize(rec: dict) -> dict | None:
    registry_id = (rec.get("ctNumber") or "").strip()
    if not registry_id:
        return None
    title = (rec.get("ctTitle") or rec.get("shortTitle") or "").strip() or None
    sponsor = (rec.get("sponsor") or "").strip() or None
    raw = {k: rec.get(k) for k in _RAW_KEYS if rec.get(k) is not None}
    # No dedicated cross-ref field in the list payload — sweep id-ish/free text.
    secondary_ids = extract_ncts(
        registry_id, rec.get("ctTitle"), rec.get("shortTitle"), rec.get("conditions")
    )
    return {
        "registry_id": registry_id,
        "title": title,
        "status": _status_label(rec.get("ctStatus")),
        "sponsor": sponsor,
        "secondary_ids": secondary_ids,
        "raw": raw,
    }


def fetch(query: str, limit: int = 100) -> list[dict]:
    """Search EU CTIS for ``query``; return up to ``limit`` normalized records.

    Never raises: returns ``[]`` (with a logged warning) on any failure.
    """
    query = (query or "").strip()
    if not query:
        return []
    out: list[dict] = []
    try:
        with httpx.Client(timeout=_TIMEOUT, headers=_HEADERS) as client:
            page = 1
            while len(out) < limit:
                body = {
                    "pagination": {"page": page, "size": PAGE_SIZE},
                    "searchCriteria": {"containAll": query},
                }
                resp = client.post(SEARCH_URL, json=body)
                resp.raise_for_status()
                data = resp.json()
                records = data.get("data") or []
                for rec in records:
                    norm = _normalize(rec) if isinstance(rec, dict) else None
                    if norm:
                        out.append(norm)
                        if len(out) >= limit:
                            break
                pag = data.get("pagination") or {}
                if not records or not pag.get("nextPage"):
                    break
                page += 1
    except Exception as exc:  # noqa: BLE001 — degrade to [], never crash the sync
        logger.warning("ctis.fetch(%r) failed: %s", query, exc)
        return out  # whatever we managed to collect before the failure
    logger.info("ctis.fetch(%r): %d records", query, len(out))
    return out

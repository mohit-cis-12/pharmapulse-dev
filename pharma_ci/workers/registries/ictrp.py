"""WHO ICTRP adapter (slice 4.1 — D11 P075-S001 MVP).

The WHO International Clinical Trials Registry Platform aggregates the primary
registries and — crucially for dedup — its records carry ``Secondary_ID`` /
``Secondary IDs`` fields that frequently cite the CT.gov ``NCT`` number, which is
exactly the cross-ref this slice links on.

ICTRP serves its trial records as **XML**, so this adapter parses with stdlib
``xml.etree.ElementTree`` and normalizes the standard ICTRP ``<Trial>`` element
(``TrialID``, ``Public_title`` / ``Scientific_title``, ``Recruitment_Status``,
``Primary_sponsor``, ``Secondary_ID``). The parser is tag-tolerant (the export
schema's casing/spacing has drifted over the years) and a regex sweep also pulls
any ``NCT########`` out of every field.

LIVE-ACCESS NOTE (probed 2026-06): the WHO search portal's programmatic surface
is access-gated — ``/api/*`` 404s, ``TrialSearch.aspx`` / ``ICTRPService.asmx``
redirect to ``NoAccess.aspx``, and bulk crawl requires WHO-issued credentials
(email ictrpinfo@who.int). So against the public endpoint this adapter degrades
to ``[]`` (logged warning) until a reachable XML endpoint / credentials are
configured via ``ICTRP_SEARCH_URL``. The resilience contract makes that a clean
no-op, not a failure: it NEVER raises.
"""
from __future__ import annotations

import logging
import os
from xml.etree import ElementTree as ET

import httpx

from workers.registries import extract_ncts

logger = logging.getLogger(__name__)

# Best-effort public XML search endpoint. Overridable via env for when WHO
# crawl credentials / a reachable mirror are provisioned (the portal's own
# search endpoints are access-gated, see the module docstring).
SEARCH_URL = os.getenv("ICTRP_SEARCH_URL", "https://trialsearch.who.int/api/Trial")
_TIMEOUT = 30.0
_HEADERS = {
    "Accept": "application/xml,text/xml,*/*",
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"
    ),
}

# Candidate child tags for each normalized field, in priority order. Matched
# case-insensitively and ignoring spaces/underscores so schema drift
# ("Public_title" vs "public title" vs "Public_Title") still resolves.
_FIELD_TAGS = {
    "registry_id": ("TrialID", "main_id", "Internal_Number", "TrialIdentifier"),
    "title": ("Public_title", "Scientific_title", "Title", "Public_Title"),
    "status": ("Recruitment_Status", "Recruitment_status", "Trial_Status", "Status"),
    "sponsor": ("Primary_sponsor", "Primary_Sponsor", "Sponsor", "Source_Support"),
}
_SECONDARY_TAGS = ("secondaryid", "secondaryids", "secid", "secondarysponsor")


def _key(tag: str) -> str:
    """Normalize an XML tag (strip namespace, spaces, underscores; lower)."""
    local = tag.rsplit("}", 1)[-1]  # drop any {namespace}
    return local.replace("_", "").replace(" ", "").lower()


def _child_text(trial: ET.Element, candidates: tuple[str, ...]) -> str | None:
    wanted = {_key(c) for c in candidates}
    for child in trial.iter():
        if child is trial:
            continue
        if _key(child.tag) in wanted:
            text = (child.text or "").strip()
            if text:
                return text
    return None


def _secondary_ids(trial: ET.Element) -> list[str]:
    """Explicit Secondary_ID values + any NCT swept from the whole record."""
    explicit: list[str] = []
    for child in trial.iter():
        if _key(child.tag) in _SECONDARY_TAGS:
            text = (child.text or "").strip()
            if text:
                explicit.append(text)
    # Sweep every text node so an NCT inside Secondary_ID / title / ids is caught.
    all_text = " ".join((el.text or "") for el in trial.iter())
    ncts = extract_ncts(all_text, *explicit)
    # Keep explicit non-NCT ids too (e.g. EUCTR numbers) — de-duplicated.
    out: list[str] = list(ncts)
    seen = {s.upper() for s in out}
    for sid in explicit:
        if sid and sid.upper() not in seen:
            seen.add(sid.upper())
            out.append(sid)
    return out


def _normalize(trial: ET.Element) -> dict | None:
    registry_id = _child_text(trial, _FIELD_TAGS["registry_id"])
    if not registry_id:
        return None
    registry_id = registry_id.strip()
    secondary_ids = _secondary_ids(trial)
    return {
        "registry_id": registry_id,
        "title": _child_text(trial, _FIELD_TAGS["title"]),
        "status": _child_text(trial, _FIELD_TAGS["status"]),
        "sponsor": _child_text(trial, _FIELD_TAGS["sponsor"]),
        "secondary_ids": secondary_ids,
        "raw": {
            "registry_id": registry_id,
            "secondary_ids": secondary_ids,
            "source_register": _child_text(trial, ("Source_Register", "source")),
        },
    }


def parse_xml(xml_text: str) -> list[dict]:
    """Parse ICTRP XML → normalized records. Tolerant: a malformed document or
    one bad ``<Trial>`` element never raises (returns what parsed)."""
    if not (xml_text or "").strip():
        return []
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError as exc:
        logger.warning("ictrp.parse_xml: not valid XML (%s)", exc)
        return []
    # The <Trial> element name has varied; accept any element that yields a
    # registry id. Walk every element whose local tag looks like a trial node,
    # falling back to all direct children of the root.
    out: list[dict] = []
    candidates = [el for el in root.iter() if _key(el.tag) in ("trial", "study", "record")]
    if not candidates:
        candidates = list(root)
    for el in candidates:
        try:
            norm = _normalize(el)
        except Exception:  # noqa: BLE001 — one bad node must not kill the sweep
            continue
        if norm:
            out.append(norm)
    return out


def fetch(query: str, limit: int = 100) -> list[dict]:
    """Search WHO ICTRP for ``query``; return up to ``limit`` normalized records.

    Never raises: returns ``[]`` (with a logged warning) on any failure —
    including the public endpoint being access-gated (see module docstring).
    """
    query = (query or "").strip()
    if not query:
        return []
    try:
        with httpx.Client(timeout=_TIMEOUT, headers=_HEADERS) as client:
            resp = client.get(SEARCH_URL, params={"query": query}, follow_redirects=True)
            resp.raise_for_status()
            ctype = resp.headers.get("content-type", "")
            if "xml" not in ctype.lower() and "<" not in resp.text[:200]:
                # Access-gated portals hand back an HTML "no access" page — treat
                # as an empty, non-fatal result rather than mis-parsing HTML.
                logger.warning(
                    "ictrp.fetch(%r): non-XML response (content-type=%r) — "
                    "endpoint likely access-gated; degrading to []", query, ctype
                )
                return []
            records = parse_xml(resp.text)
    except Exception as exc:  # noqa: BLE001 — degrade to [], never crash the sync
        logger.warning("ictrp.fetch(%r) failed: %s", query, exc)
        return []
    out = records[:limit]
    logger.info("ictrp.fetch(%r): %d records", query, len(out))
    return out

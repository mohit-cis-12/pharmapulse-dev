"""PubMed ingestion via the NCBI E-utilities API (esearch + esummary).

The master monitoring sheet carries per-asset PubMed boolean strings. A PubMed
*search* page is a SPA / not a stable listing, so we read the same query through
the official E-utilities JSON API — the exact mirror of the clinicaltrials.py
connector. The crawler detects a pubmed.ncbi.nlm.nih.gov source and routes it
here; each recent article becomes a candidate that flows through the normal
dedup -> filter -> enrich -> feed pipeline.

We translate the bookmark's ``?term=`` (the PubMed boolean string) into an
``esearch`` query, restrict to the recency window server-side (``reldate`` +
``datetype=edat``), then hydrate titles/dates via ``esummary`` — turning a static
PubMed query into a live "new literature" monitor.

NCBI allows ~3 req/s anonymously (10/s with an API key). An optional ``NCBI_API_KEY``
(env or the source's ``auth_config``) is appended when present; it is not required.
"""
from __future__ import annotations

import logging
import math
import os
from datetime import datetime, timezone
from urllib.parse import parse_qs, urlparse

import httpx

logger = logging.getLogger(__name__)

_ESEARCH = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esearch.fcgi"
_ESUMMARY = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esummary.fcgi"
_TIMEOUT = 25.0


def is_pubmed_url(url: str) -> bool:
    """True for any PubMed / E-utilities URL."""
    try:
        host = (urlparse(url).hostname or "").lower()
        return "pubmed.ncbi.nlm.nih.gov" in host or "eutils.ncbi.nlm.nih.gov" in host
    except Exception:  # noqa: BLE001
        return False


def _term_from(url: str) -> str:
    """The PubMed boolean string from the bookmark's ``?term=`` (or ``?q=``)."""
    qs = parse_qs(urlparse(url).query)
    return (qs.get("term") or qs.get("q") or [""])[0].strip()


def _api_key(auth_config: dict | None = None) -> str | None:
    """The NCBI key: the per-source override, else the env var.

    ``sources.auth_config`` stores its credentials Fernet-encrypted, so the value must be
    decrypted before use — sending the ciphertext as ``api_key`` would just be rejected by
    NCBI. ``decrypt_config`` passes legacy plaintext through unchanged.
    """
    from app.crypto import decrypt_config

    decrypted = decrypt_config(auth_config) or {}
    if decrypted.get("api_key"):
        return str(decrypted["api_key"])
    return os.environ.get("NCBI_API_KEY") or None


def _parse_dt(s: str | None) -> datetime | None:
    """Parse any of PubMed's date shapes to a UTC datetime, else None.

    Handles ``2026/07/08 12:57`` and ``2026/07/08`` (history / sortpubdate) and
    ``2026 Jul 8`` / ``2026 Jul`` / ``2026`` (pubdate / epubdate). A partial or
    unparseable value yields None.
    """
    s = (s or "").strip()
    if not s:
        return None
    head = s.split(" ")[0] if "/" in s else s   # drop the "HH:MM" on slash dates
    for fmt in ("%Y/%m/%d", "%Y/%m", "%Y %b %d", "%Y %b", "%Y"):
        src = head if fmt.startswith("%Y/") else s
        try:
            return datetime.strptime(src, fmt).replace(tzinfo=timezone.utc)
        except ValueError:
            continue
    return None


def _pubmed_entry_date(rec: dict) -> datetime | None:
    """The date the article APPEARED in PubMed — the ``pubmed`` (fallback ``entrez``
    / ``medline``) entry in esummary's ``history``.

    This is exactly the ``edat`` the recency window filters on, so it is both the
    correct "new literature" signal AND consistent with what the search selected —
    UNLIKE ``sortpubdate`` / ``pubdate``, which is the JOURNAL ISSUE date and is
    frequently POST-DATED (an article that appeared in June assigned to a December
    issue reports ``2026/12/31``). Using the issue date floated stale/future items
    to the very top of the feed (it is the feed's sort + display key); the entry
    date fixes that.
    """
    first: dict[str, str] = {}
    for h in rec.get("history") or []:
        st = (h.get("pubstatus") or "").lower()
        d = (h.get("date") or "").strip()
        if st and d:
            first.setdefault(st, d)
    for st in ("pubmed", "entrez", "medline"):
        dt = _parse_dt(first.get(st))
        if dt:
            return dt
    return None


def fetch_pubmed(
    search_url: str,
    recency_hours: int = 168,
    max_results: int = 50,
    *,
    auth_config: dict | None = None,
) -> list[dict]:
    """Return recent PubMed articles matching the bookmark's boolean ``term``.

    Each item: ``{url, title, published}`` where ``url`` is the canonical PubMed
    article page, ``title`` is the article title, and ``published`` is the entry
    date. Raises on a hard API failure so the caller can mark the source degraded.
    Returns ``[]`` for an empty/absent term or no hits.
    """
    term = _term_from(search_url)
    if not term:
        return []
    key = _api_key(auth_config)
    reldate = max(1, math.ceil(recency_hours / 24))

    es_params = {
        "db": "pubmed", "retmode": "json", "term": term,
        "reldate": str(reldate), "datetype": "edat",
        "sort": "date", "retmax": str(max_results),
    }
    if key:
        es_params["api_key"] = key
    resp = httpx.get(_ESEARCH, params=es_params, timeout=_TIMEOUT,
                     headers={"Accept": "application/json"})
    resp.raise_for_status()
    idlist = ((resp.json().get("esearchresult") or {}).get("idlist")) or []
    if not idlist:
        logger.info("pubmed: 0 recent articles for %s", search_url)
        return []

    su_params = {"db": "pubmed", "retmode": "json", "id": ",".join(idlist)}
    if key:
        su_params["api_key"] = key
    resp2 = httpx.get(_ESUMMARY, params=su_params, timeout=_TIMEOUT,
                      headers={"Accept": "application/json"})
    resp2.raise_for_status()
    result = (resp2.json().get("result") or {})

    out: list[dict] = []
    now = datetime.now(timezone.utc)
    for pmid in idlist:
        rec = result.get(pmid) or {}
        title = (rec.get("title") or "").strip().rstrip(".")
        if not title:
            continue
        # DISPLAY/SORT date = when the article appeared in PubMed (the edat we
        # filtered on). Prefer the history entry date, then the electronic pub
        # date; only fall back to the journal ISSUE date (sortpubdate/pubdate)
        # when it is NOT post-dated into the future — a future issue date must
        # never masquerade as fresh at the top of the feed.
        published = _pubmed_entry_date(rec) or _parse_dt(rec.get("epubdate"))
        if published is None:
            issue = _parse_dt(rec.get("sortpubdate") or rec.get("pubdate"))
            if issue is not None and issue <= now:
                published = issue
        out.append({
            "url": f"https://pubmed.ncbi.nlm.nih.gov/{pmid}/",
            "title": title,
            "published": published,
        })
    logger.info("pubmed: %s recent articles for %s", len(out), search_url)
    return out

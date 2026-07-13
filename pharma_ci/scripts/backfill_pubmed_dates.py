"""Backfill correct PubMed dates onto already-ingested articles.

The PubMed connector used to store the JOURNAL ISSUE date (``sortpubdate`` /
``pubdate``) as ``published_at`` — which is frequently POST-DATED into the future
(a June article assigned to a December issue reports ``2026/12/31``). Because the
feed sorts AND displays on that date, those items floated to the very top of the
Breast-Cancer feed with a wrong, often-future date.

``crawler/pubmed.py`` now derives the date from the PubMed ENTRY date (the
``pubmed`` / ``entrez`` entry in esummary ``history`` — the same ``edat`` the
recency window filters on). This script re-derives that date for every already-
ingested PubMed article and corrects ``published_at`` + ``event_date``.

Idempotent. Dry-run by default; pass ``--apply`` to write.

    docker exec pharma_ci-api-1 python scripts/backfill_pubmed_dates.py           # dry-run
    docker exec pharma_ci-api-1 python scripts/backfill_pubmed_dates.py --apply
"""
from __future__ import annotations

import re
import sys
import time
from datetime import datetime, timezone

import httpx
from sqlalchemy import text

from app.database import SessionLocal

_ESUMMARY = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esummary.fcgi"
_PMID_RE = re.compile(r"pubmed\.ncbi\.nlm\.nih\.gov/(\d+)")


def _parse_dt(s):
    s = (s or "").strip()
    if not s:
        return None
    head = s.split(" ")[0] if "/" in s else s
    for fmt in ("%Y/%m/%d", "%Y/%m", "%Y %b %d", "%Y %b", "%Y"):
        src = head if fmt.startswith("%Y/") else s
        try:
            return datetime.strptime(src, fmt).replace(tzinfo=timezone.utc)
        except ValueError:
            continue
    return None


def _entry_date(rec):
    first = {}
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


def _corrected(rec, now):
    published = _entry_date(rec) or _parse_dt(rec.get("epubdate"))
    if published is None:
        issue = _parse_dt(rec.get("sortpubdate") or rec.get("pubdate"))
        if issue is not None and issue <= now:
            published = issue
    return published


def main(apply: bool) -> None:
    now = datetime.now(timezone.utc)
    with SessionLocal() as db:
        rows = db.execute(text(
            "SELECT a.id, a.url, a.published_at, a.event_date "
            "FROM articles a WHERE a.url ~ 'pubmed\\.ncbi\\.nlm\\.nih\\.gov/[0-9]+'"
        )).all()
    # Map pmid -> [(article_id, published_at, event_date)]
    by_pmid: dict[str, list] = {}
    for aid, url, pub, evt in rows:
        m = _PMID_RE.search(url or "")
        if m:
            by_pmid.setdefault(m.group(1), []).append((aid, pub, evt))
    pmids = list(by_pmid)
    print(f"{len(rows)} pubmed articles, {len(pmids)} distinct PMIDs")

    corrections: list[tuple] = []  # (article_id, new_date)
    for i in range(0, len(pmids), 200):
        batch = pmids[i:i + 200]
        try:
            resp = httpx.get(_ESUMMARY, params={
                "db": "pubmed", "retmode": "json", "id": ",".join(batch),
            }, timeout=30, headers={"Accept": "application/json"})
            resp.raise_for_status()
            result = resp.json().get("result") or {}
        except Exception as exc:  # noqa: BLE001
            print(f"  batch {i}: esummary failed ({exc}) — skipping")
            continue
        for pmid in batch:
            rec = result.get(pmid) or {}
            new_dt = _corrected(rec, now)
            if new_dt is None:
                continue
            for aid, pub, evt in by_pmid[pmid]:
                # Only correct when the stored date actually differs (by day).
                if pub is None or pub.date() != new_dt.date():
                    corrections.append((aid, new_dt, pub, evt))
        time.sleep(0.34)  # ~3 req/s anonymous NCBI limit
        print(f"  ...{min(i + 200, len(pmids))}/{len(pmids)} PMIDs")

    future_fixed = sum(1 for _a, nd, pub, _e in corrections if pub and pub > now)
    print(f"\n{len(corrections)} articles need a date correction "
          f"({future_fixed} were future-dated)")
    for aid, nd, pub, evt in corrections[:20]:
        print(f"  {str(aid)[:8]}  {str(pub.date()) if pub else 'None':>10} -> {nd.date()}")
    if len(corrections) > 20:
        print(f"  ... +{len(corrections) - 20} more")

    if not apply:
        print("\nDRY-RUN — re-run with --apply to write.")
        return

    with SessionLocal() as db:
        for aid, nd, pub, evt in corrections:
            # published_at always corrected. event_date is corrected too when it
            # was synced to the old published_at (the PubMed case — enrich sets
            # event_date = published_at); a divergent event_date is left alone.
            sync_evt = evt is None or (pub is not None and evt is not None and evt.date() == pub.date())
            if sync_evt:
                db.execute(text(
                    "UPDATE articles SET published_at=:d, event_date=:d WHERE id=:id"
                ), {"d": nd, "id": aid})
            else:
                db.execute(text(
                    "UPDATE articles SET published_at=:d WHERE id=:id"
                ), {"d": nd, "id": aid})
        db.commit()
    print(f"\nAPPLIED {len(corrections)} corrections.")


if __name__ == "__main__":
    main(apply="--apply" in sys.argv)

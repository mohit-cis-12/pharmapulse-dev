"""Restore real PubMed titles onto articles whose title was clobbered by a
bot-block interstitial ("Checking your browser", etc.).

The full-text fetch of a Cloudflare-fronted pubmed.ncbi.nlm.nih.gov page returned
an interstitial whose <title> overwrote the good esummary title. crawl_tasks.py
now refuses that overwrite; this repairs the rows already damaged by re-fetching
the title from esummary by PMID.

    docker exec pharma_ci-api-1 python scripts/backfill_interstitial_titles.py           # dry-run
    docker exec pharma_ci-api-1 python scripts/backfill_interstitial_titles.py --apply
"""
from __future__ import annotations

import re
import sys
import time

import httpx
from sqlalchemy import text

from app.database import SessionLocal
from app.materiality import is_interstitial_title

_ESUMMARY = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esummary.fcgi"
_PMID_RE = re.compile(r"pubmed\.ncbi\.nlm\.nih\.gov/(\d+)")


def main(apply: bool) -> None:
    with SessionLocal() as db:
        rows = db.execute(text(
            "SELECT id, url FROM articles WHERE title ILIKE 'checking your browser%' "
            "OR title ILIKE 'just a moment%' OR title ILIKE 'access denied%' "
            "OR title ILIKE 'attention required%'"
        )).all()
    by_pmid: dict[str, list] = {}
    for aid, url in rows:
        m = _PMID_RE.search(url or "")
        if m:
            by_pmid.setdefault(m.group(1), []).append(aid)
    pmids = list(by_pmid)
    print(f"{len(rows)} interstitial-title articles, {len(pmids)} distinct PMIDs")

    fixes: list[tuple] = []  # (article_id, real_title)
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
            title = (result.get(pmid, {}).get("title") or "").strip().rstrip(".")
            if title and not is_interstitial_title(title):
                for aid in by_pmid[pmid]:
                    fixes.append((aid, title))
        time.sleep(0.34)

    print(f"\n{len(fixes)} titles recoverable")
    for aid, t in fixes[:15]:
        print(f"  {str(aid)[:8]}  {t[:80]}")
    if len(fixes) > 15:
        print(f"  ... +{len(fixes) - 15} more")

    if not apply:
        print("\nDRY-RUN — re-run with --apply to write.")
        return
    with SessionLocal() as db:
        for aid, t in fixes:
            db.execute(text("UPDATE articles SET title=:t WHERE id=:id"),
                       {"t": t, "id": aid})
        db.commit()
    print(f"\nAPPLIED {len(fixes)} title restorations.")


if __name__ == "__main__":
    main(apply="--apply" in sys.argv)

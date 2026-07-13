"""Repair article titles corrupted by the page-<title> overwrite and CDATA wrappers.

Three classes, all now prevented at ingestion:

1. **CT.gov** — ``fetch_full_text`` overwrote the connector's clean
   ``"[STATUS] Brief Title"`` with the study page's site chrome
   ``"Study Details | NCT… | <brief title> | ClinicalTrials.gov"``. Restored by
   re-reading briefTitle+overallStatus from the v2 API (so the SAME trial captured
   by two sources gets the SAME title again, which is what dedup needs).
2. **PubMed** — page <title> is ``"<article title> - PubMed"``; the suffix is stripped.
3. **CDATA** — JS listing DOMs emit ``＜![CDATA[ … ]]＞`` as the anchor text; unwrapped
   with the same ``clean_title`` the spider now applies at ingestion.

Idempotent. Dry-run by default; ``--apply`` to write.

    docker exec pharma_ci-api-1 python scripts/backfill_titles.py           # dry-run
    docker exec pharma_ci-api-1 python scripts/backfill_titles.py --apply
"""
from __future__ import annotations

import re
import sys
import time

import httpx
from sqlalchemy import text

from app.database import SessionLocal
from crawler.spiders.rss_spider import clean_title

_CT_API = "https://clinicaltrials.gov/api/v2/studies"
_NCT_RE = re.compile(r"(NCT\d{8})", re.I)


def _ctgov_titles(ncts: list[str]) -> dict[str, str]:
    """{nct: "[STATUS] Brief Title"} from the v2 API, batched."""
    out: dict[str, str] = {}
    for i in range(0, len(ncts), 50):
        batch = ncts[i:i + 50]
        try:
            r = httpx.get(_CT_API, params={
                "filter.ids": ",".join(batch), "pageSize": "50", "countTotal": "false",
            }, timeout=30, headers={"Accept": "application/json"})
            r.raise_for_status()
            data = r.json()
        except Exception as exc:  # noqa: BLE001
            print(f"  ct.gov batch {i} failed ({exc}) — skipping")
            continue
        for study in data.get("studies", []) or []:
            proto = study.get("protocolSection", {})
            ident = proto.get("identificationModule", {})
            status = (proto.get("statusModule", {}) or {}).get("overallStatus") or ""
            nct = ident.get("nctId")
            bt = ident.get("briefTitle") or ident.get("officialTitle")
            if nct and bt:
                out[nct] = f"[{status}] {bt}" if status else bt
        time.sleep(0.3)
        print(f"  ...ct.gov {min(i + 50, len(ncts))}/{len(ncts)}")
    return out


def main(apply: bool) -> None:
    fixes: list[tuple] = []  # (id, old, new, kind)

    with SessionLocal() as db:
        # ---- 1. CT.gov site-chrome titles ----
        rows = db.execute(text(
            "SELECT id, url, title FROM articles "
            "WHERE title LIKE 'Study Details |%' OR title LIKE '%| ClinicalTrials.gov'"
        )).all()
        ncts: dict[str, list] = {}
        for aid, url, title in rows:
            m = _NCT_RE.search(url or "") or _NCT_RE.search(title or "")
            if m:
                ncts.setdefault(m.group(1).upper(), []).append((aid, title))
        print(f"CT.gov: {len(rows)} corrupted titles, {len(ncts)} distinct NCTs")
        resolved = _ctgov_titles(list(ncts)) if ncts else {}
        for nct, items in ncts.items():
            new = resolved.get(nct)
            if not new:
                continue
            for aid, old in items:
                if old != new:
                    fixes.append((aid, old, new, "ctgov"))

        # ---- 2. PubMed "- PubMed" suffix ----
        rows = db.execute(text(
            "SELECT id, title FROM articles WHERE title LIKE '%- PubMed'"
        )).all()
        for aid, title in rows:
            new = re.sub(r"\s*-\s*PubMed\s*$", "", title).strip()
            if new and new != title:
                fixes.append((aid, title, new, "pubmed"))

        # ---- 3. CDATA wrappers ----
        rows = db.execute(text(
            "SELECT id, title FROM articles WHERE title ~ 'CDATA'"
        )).all()
        for aid, title in rows:
            new = clean_title(title)
            if new and new != "(untitled)" and new != title:
                fixes.append((aid, title, new, "cdata"))

    from collections import Counter
    print(f"\n{len(fixes)} titles to repair:", dict(Counter(k for *_x, k in fixes)))
    for aid, old, new, kind in fixes[:12]:
        print(f"  [{kind:6}] {old[:58]!r}\n           -> {new[:58]!r}")
    if len(fixes) > 12:
        print(f"  ... +{len(fixes) - 12} more")

    if not apply:
        print("\nDRY-RUN — re-run with --apply to write.")
        return
    with SessionLocal() as db:
        for aid, _old, new, _k in fixes:
            db.execute(text("UPDATE articles SET title=:t WHERE id=:id"), {"t": new, "id": aid})
        db.commit()
    print(f"\nAPPLIED {len(fixes)} title repairs.")


if __name__ == "__main__":
    main(apply="--apply" in sys.argv)

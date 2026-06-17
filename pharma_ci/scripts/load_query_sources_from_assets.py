"""Load per-asset query-API sources (PubMed + ClinicalTrials.gov) for a feed from the
extracted master-Excel assets — so each asset's literature + trial activity is monitored
live through the official APIs (crawler/pubmed.py, crawler/clinicaltrials.py).

For each asset:
  * ``pubmed_string``      -> a PubMed source: url ``pubmed.ncbi.nlm.nih.gov/?term=<string>``
                             (kind=pubmed). The boolean string is passed verbatim to esearch.
  * ``ct_keyword_string``  -> a ClinicalTrials.gov source: url ``clinicaltrials.gov/search?term=<syns>``
                             (kind=clinicaltrials). Slash-separated synonyms become a quoted OR query;
                             an already-boolean string is passed through.

Both are scoped to the feed ONLY (a dedicated source_feeds row), so they never source-surface
into another indication. ``scraping_method=scrapy`` (routing is URL/kind-based, not method-based).
Idempotent: a URL already present is skipped; a missing source_feeds link is still ensured.

Run:  python scripts/load_query_sources_from_assets.py BC_HRP scripts/bc_assets.json [--no-pubmed] [--no-ctgov]
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from urllib.parse import quote

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import select  # noqa: E402

from app.database import SessionLocal  # noqa: E402
from app.indications import is_valid_feed  # noqa: E402
from app.models.source import ScrapingMethod, Source, SourceStatus, SourceType  # noqa: E402
from app.models.source_feed import SourceFeed  # noqa: E402


def _ct_term(s: str) -> str:
    """Normalize a ct_keyword_string into a CT.gov term: pass boolean through; else OR the syns."""
    s = (s or "").strip()
    if not s:
        return ""
    if " OR " in s or '"' in s:
        return s
    syns = [p.strip() for p in re.split(r"\s*/\s*", s) if p.strip()]
    if not syns:
        return ""
    return "(" + " OR ".join(f'"{x}"' for x in syns) + ")" if len(syns) > 1 else f'"{syns[0]}"'


def _ensure_feed(db, source_id, feed_key) -> int:
    if db.execute(select(SourceFeed.id).where(
            SourceFeed.source_id == source_id, SourceFeed.feed_key == feed_key).limit(1)
    ).scalar_one_or_none() is not None:
        return 0
    db.add(SourceFeed(source_id=source_id, feed_key=feed_key, enabled=True))
    return 1


def _add(db, *, name, url, kind, feed, seen) -> int:
    if not url or url in seen:
        return 0
    seen.add(url)
    existing = db.execute(select(Source.id).where(Source.url == url).limit(1)).scalar_one_or_none()
    if existing is not None:
        _ensure_feed(db, existing, feed)
        return 0
    src = Source(
        name=name, url=url, source_type=SourceType.clinical,
        scraping_method=ScrapingMethod.scrapy, status=SourceStatus.active, trust_score=9,
        therapy_areas=[feed], crawl_frequency_minutes=720, rate_limit_per_minute=3,
        respect_robots_txt=True, crawl_batch_group=f"bm_{kind}",
        scrapegraph_config={"mode": "auto", "recency_hours": 168, "kind": kind, "feed_key": feed},
    )
    db.add(src)
    db.flush()
    _ensure_feed(db, src.id, feed)
    return 1


def load(feed_key: str, assets_path: Path, *, do_pubmed: bool, do_ctgov: bool) -> int:
    feed_key = feed_key.strip().upper()
    data = json.loads(assets_path.read_text(encoding="utf-8"))
    seen: set[str] = set()
    pm = ct = 0
    with SessionLocal() as db:
        if not is_valid_feed(db, feed_key):
            print(f"load_query_sources: {feed_key} is not a registered/enabled feed.")
            return 2
        for a in data:
            asset = a.get("asset") or "asset"
            if do_pubmed:
                ps = (a.get("pubmed_string") or "").strip()
                if ps:
                    pm += _add(db, name=f"PubMed — {asset}"[:255],
                               url=f"https://pubmed.ncbi.nlm.nih.gov/?term={quote(ps)}",
                               kind="pubmed", feed=feed_key, seen=seen)
            if do_ctgov:
                term = _ct_term(a.get("ct_keyword_string", ""))
                if term:
                    ct += _add(db, name=f"CT — {asset}"[:255],
                               url=f"https://clinicaltrials.gov/search?term={quote(term)}",
                               kind="clinicaltrials", feed=feed_key, seen=seen)
        db.commit()
    print(f"load_query_sources: feed {feed_key} — added {pm} PubMed + {ct} CT.gov source(s) "
          f"(existing URLs skipped, feed links ensured).")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("feed_key")
    ap.add_argument("assets_json")
    ap.add_argument("--no-pubmed", action="store_true")
    ap.add_argument("--no-ctgov", action="store_true")
    args = ap.parse_args()
    return load(args.feed_key, Path(args.assets_json),
                do_pubmed=not args.no_pubmed, do_ctgov=not args.no_ctgov)


if __name__ == "__main__":
    raise SystemExit(main())

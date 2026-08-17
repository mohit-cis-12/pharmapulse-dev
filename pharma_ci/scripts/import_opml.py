"""Import a curated OPML feed list into the source registry, with the RIGHT fetch method.

An analyst curates monitoring in a feed reader and exports OPML. Until now there was no way to
load one: `import_sources_csv.py` is the closest tool and it hardcodes
``scraping_method=ScrapingMethod.scrapy``, which is wrong for every entry in an OPML — an OPML
contains *feed* URLs, and pointing the HTML listing spider at an RSS document makes it parse XML
as a web page.

That mattered concretely. `C:\\Dikshant\\Kras\\KRAS monitoring.opml` holds 186 curated feeds — 177
Google News company alerts, a KRAS-scoped ClinicalTrials.gov RSS query, and an EU CTIS RSS query —
and production was measured on 2026-08-17 carrying **zero** of them: no `news.google.com` source
existed anywhere on the platform, and neither trial feed was present. The analyst's curation had
simply never been loaded, which is why the KRAS feed showed almost no trial coverage.

Method is chosen per URL, because getting it wrong is silent:

* a feed URL (``/rss``, ``/feed``, ``.xml``, Google News/Alerts, the CT.gov and CTIS RSS
  endpoints) -> ``ScrapingMethod.rss``, polled by ``dispatch_rss_sources`` every 30 minutes;
* anything else -> ``ScrapingMethod.scrapy``, the listing crawler.

Both planes are written, exactly as `import_sources_csv` does: ``therapy_areas`` +
``scrapegraph_config.feed_key`` (legacy 1:1) AND a ``source_feeds`` row (authoritative N:M).
Without the latter a non-MASH/AUD/ALD source falls back to the legacy ``KNOWN_FEEDS`` gate in
`listing_spider` and its articles route nowhere.

Dry run by default, like every other loader here. Idempotent: a URL already present is skipped,
but its ``source_feeds`` link is still ensured, so re-running repairs a missing link.

    python scripts/import_opml.py "KRAS monitoring.opml" --feed KRAS
    python scripts/import_opml.py "KRAS monitoring.opml" --feed KRAS --apply
"""
from __future__ import annotations

import argparse
import csv
import sys
import xml.etree.ElementTree as ET
from pathlib import Path
from urllib.parse import urlparse

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import select  # noqa: E402

from app.database import SessionLocal  # noqa: E402
from app.indications import get_enabled_keys  # noqa: E402
from app.models.source import (  # noqa: E402
    ScrapingMethod,
    Source,
    SourceStatus,
    SourceType,
)
from app.models.source_feed import SourceFeed  # noqa: E402

#: URL shapes that ARE a feed document. Anything matching is polled by the RSS spider.
_FEED_HINTS = (
    "news.google.com/rss", "google.com/alerts/feeds", "/rss", "/feed", ".xml",
    "ctis-public-api/rss", "clinicaltrials.gov/api/rss", "format=rss", "type=rss",
)
#: Registries publish slowly and in bursts — a wider look-back avoids missing a quiet week.
_SLOW_HOSTS = ("clinicaltrials.gov", "euclinicaltrials.eu", "who.int", "ema.europa.eu")


def classify(url: str) -> tuple[ScrapingMethod, SourceType, int]:
    """(fetch method, source type, recency hours) for one OPML entry."""
    u = url.lower()
    host = (urlparse(u).hostname or "")
    method = (ScrapingMethod.rss if any(h in u for h in _FEED_HINTS)
              else ScrapingMethod.scrapy)
    # clinicaltrials.gov is the exception, and it MUST come after the feed test above.
    # `listing_spider` sends any clinicaltrials.gov URL to the CT.gov API via
    # `is_clinicaltrials_url` -> `fetch_recent_trials`, which reads the very query the OPML
    # carries (`?term=` maps to `query.term`) and returns structured studies. Routing it to the
    # RSS spider instead "works" and produces nothing usable: the feed yields
    # `clinicaltrials.gov/study/NCT…` links, and those pages are a JavaScript SPA whose HTML
    # holds ~24 words, so extraction fails and no article is ever created. Measured on staging
    # 2026-08-17: 10 raw documents, every one `extraction_status=failed` at http 200, 0 articles.
    if "clinicaltrials.gov" in host:
        method = ScrapingMethod.scrapy
    if "clinicaltrials.gov" in host or "euclinicaltrials.eu" in host:
        stype = SourceType.clinical
    elif "news.google.com" in host or "google.com" in host:
        stype = SourceType.news
    else:
        stype = SourceType.company
    return method, stype, (168 if any(h in host for h in _SLOW_HOSTS) else 72)


def parse_opml(path: Path) -> list[dict]:
    """Every outline node carrying an ``xmlUrl``, with the folder it sits in."""
    root = ET.parse(path).getroot()
    parents = {child: parent for parent in root.iter() for child in parent}

    def folder(node) -> str:
        names, p = [], parents.get(node)
        while p is not None and p.tag == "outline":
            names.append(p.get("text") or p.get("title") or "?")
            p = parents.get(p)
        return " / ".join(reversed(names))

    out = []
    for node in root.iter("outline"):
        url = (node.get("xmlUrl") or "").strip()
        if not url.startswith("http"):
            continue
        out.append({
            "url": url,
            "name": (node.get("text") or node.get("title") or "").strip()[:200],
            "folder": folder(node),
        })
    return out


def read_feeds(path: Path) -> list[dict]:
    """Feed entries from an ``.opml`` OR a reviewed ``.csv`` (``url,name,folder``).

    The CSV form exists because an OPML is verbose and awkward to eyeball — a 186-feed export runs
    to 50 KB of duplicated title attributes — while what actually gets loaded is three fields per
    row. Exporting to CSV first lets a human read exactly what will be created, and is the form
    that survives being moved between machines.
    """
    if path.suffix.lower() == ".csv":
        with path.open(newline="", encoding="utf-8-sig") as fh:
            return [
                {"url": (r.get("url") or "").strip(),
                 "name": (r.get("name") or "").strip()[:200],
                 "folder": (r.get("folder") or "").strip()}
                for r in csv.DictReader(fh)
                if (r.get("url") or "").strip().startswith("http")
            ]
    return parse_opml(path)


def _ensure_link(db, source_id, feed_key: str) -> int:
    """Idempotently link a source to a feed in the authoritative N:M plane."""
    exists = db.execute(
        select(SourceFeed.id).where(
            SourceFeed.source_id == source_id, SourceFeed.feed_key == feed_key
        ).limit(1)
    ).scalar_one_or_none()
    if exists is not None:
        return 0
    db.add(SourceFeed(source_id=source_id, feed_key=feed_key, enabled=True))
    return 1


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("opml", help="path to the .opml file, or a reviewed .csv "
                                 "with url,name,folder columns")
    ap.add_argument("--feed", required=True, help="indication feed key, e.g. KRAS")
    ap.add_argument("--apply", action="store_true", help="write. Omit for a dry run (default).")
    ap.add_argument("--batch", default="opml", help="crawl_batch_group for the new sources")
    args = ap.parse_args()

    path = Path(args.opml)
    if not path.exists():
        print(f"import_opml: file not found: {path}")
        return 2
    entries = read_feeds(path)
    feed = args.feed.strip().upper()

    print(f"\nimport_opml — {path.name}, feed {feed}"
          f"   [{'APPLY' if args.apply else 'DRY RUN — nothing written'}]\n")
    print(f"  {len(entries)} feed(s) in the OPML")

    with SessionLocal() as db:
        valid = {k.upper() for k in get_enabled_keys(db)}
        if feed not in valid:
            print(f"  [REFUSED] {feed} is not a registered indication. Register it first —")
            print("            loading unscoped sources would route their articles nowhere.\n")
            return 2

        by_method: dict[str, int] = {}
        new, existing, linked = 0, 0, 0
        samples: list[str] = []
        for e in entries:
            method, stype, recency = classify(e["url"])
            by_method[method.value] = by_method.get(method.value, 0) + 1
            found = db.execute(
                select(Source.id).where(Source.url == e["url"]).limit(1)
            ).scalar_one_or_none()
            if found is not None:
                existing += 1
                if args.apply:
                    linked += _ensure_link(db, found, feed)
                continue
            new += 1
            if len(samples) < 6:
                samples.append(f"    [{method.value:<6}] {e['name'][:44]:<46} {e['url'][:56]}")
            if args.apply:
                src = Source(
                    name=e["name"] or urlparse(e["url"]).hostname or e["url"],
                    url=e["url"],
                    source_type=stype,
                    scraping_method=method,
                    status=SourceStatus.active,
                    trust_score=7,
                    therapy_areas=[feed],
                    crawl_frequency_minutes=30,
                    rate_limit_per_minute=6,
                    respect_robots_txt=True,
                    crawl_batch_group=args.batch,
                    scrapegraph_config={"mode": "auto", "feed_key": feed,
                                        "recency_hours": recency},
                )
                db.add(src)
                db.flush()
                linked += _ensure_link(db, src.id, feed)

        print(f"  by fetch method: {by_method}")
        print(f"  {new} new, {existing} already present\n")
        if samples:
            print("  sample of what would be created:")
            for s in samples:
                print(s)

        if args.apply:
            db.commit()
            print(f"\n  {new} source(s) created, {linked} source_feeds link(s) ensured.")
            print("  RSS sources are polled by dispatch_rss_sources every 30 minutes;")
            print("  scrapy sources by the normal listing sweep.\n")
        else:
            print("\n  Re-run with --apply to write.\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())

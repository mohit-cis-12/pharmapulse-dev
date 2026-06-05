"""Bulk-import a plain list of source URLs (one per line) into the registry.

Reads ``scripts/url_list.txt`` (or a path argument) and creates a monitored
source for every URL, auto-classifying each:

* ``clinicaltrials.gov`` → ClinicalTrials.gov API source (no scraping).
* everything else        → stealth listing-crawl source.

Feed (MASH / AUD / ALD) is inferred from the URL / query text; names are derived
from the host + last path segment. Recency defaults to 72 h (company / news) or
168 h (regulators, guidelines, trials).

SKIPPED (need official APIs, not scraping / not news listings): X/Twitter,
LinkedIn, Vimeo, iSpot.tv, YouTube, Facebook, Instagram, Zoom, USPTO trademark
search, Ausha podcast audio.

Idempotent: URLs already present (or repeated in the file) are skipped.

Run with:  python scripts/import_url_list.py [path/to/url_list.txt]
"""
from __future__ import annotations

import sys
from pathlib import Path
from urllib.parse import unquote, urlparse

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import select  # noqa: E402

from app.database import SessionLocal  # noqa: E402
from app.models.source import (  # noqa: E402
    ScrapingMethod,
    Source,
    SourceStatus,
    SourceType,
)

# Hosts we never scrape (social / video / non-news utilities).
_SKIP_HOSTS = (
    "x.com", "twitter.com", "linkedin.com", "vimeo.com", "ispot.tv",
    "youtube.com", "youtu.be", "facebook.com", "instagram.com", "t.co",
    "zoom.us", "tmsearch.uspto.gov", "ausha.co",
)
# Hosts that update slowly → a wider look-back window suits them.
_SLOW_HOST_HINTS = (
    "clinicaltrials.gov", "fda.gov", "ema.europa.eu", "pmda.go.jp", "nice.org.uk",
    "easl.eu", "aasld.org", "gastro.org", "journals.lww.com", "journal-of-hepatology",
)
_REGULATOR_HOSTS = ("fda.gov", "ema.europa.eu", "pmda.go.jp", "nice.org.uk", "gov.uk")
_NEWS_HOSTS = (
    "fierce", "endpts", "endpoints.news", "biospace", "biopharmadive", "businesswire",
    "globenewswire", "bioworld", "stocktitan", "hcplive", "ajmc", "pharmacytimes",
    "firstwordpharma", "investing.com", "chosun", "businesskorea", "jiho.jp",
    "mixonline", "lqventures", "racgp",
)


def _feed_for(url: str) -> str | None:
    low = unquote(url).lower()
    if "alcohol use disorder" in low or '"aud"' in low or "/aud" in low:
        return "AUD"
    if (
        "alcoholic liver" in low
        or "alcohol-associated liver" in low
        or "alcohol associated liver" in low
        or "alcoholic hepatitis" in low
        or '"ald"' in low
    ):
        return "ALD"
    # The datasheet is overwhelmingly MASH/NASH; default everything else to it.
    return "MASH"


def _type_for(host: str) -> SourceType:
    if any(h in host for h in _REGULATOR_HOSTS):
        return SourceType.regulator
    if any(h in host for h in _NEWS_HOSTS):
        return SourceType.news
    return SourceType.company


def _name_for(url: str) -> str:
    p = urlparse(url)
    host = (p.hostname or url).replace("www.", "")
    seg = [s for s in p.path.split("/") if s]
    tail = seg[-1].replace("-", " ").replace("_", " ").replace(".html", "").strip() if seg else ""
    tail = tail[:48]
    return f"{host} — {tail.title()}" if tail else host


def import_list(path: Path) -> None:
    if not path.exists():
        print(f"import_url_list: file not found: {path}")
        return

    seen: set[str] = set()
    added = skipped = blocked = 0
    with SessionLocal() as db:
        for raw in path.read_text(encoding="utf-8").splitlines():
            url = raw.strip()
            if not url or not url.startswith("http"):
                continue
            host = (urlparse(url).hostname or "").lower()
            if any(b in host for b in _SKIP_HOSTS):
                blocked += 1
                continue
            if url in seen:
                continue
            seen.add(url)
            if db.execute(select(Source.id).where(Source.url == url).limit(1)).scalar_one_or_none():
                skipped += 1
                continue

            is_ct = "clinicaltrials.gov" in host
            feed = _feed_for(url)
            kind = "clinicaltrials" if is_ct else "listing"
            stype = SourceType.clinical if is_ct else _type_for(host)
            recency = 168 if (is_ct or any(h in host for h in _SLOW_HOST_HINTS)) else 72
            cfg = {"mode": "auto", "recency_hours": recency, "kind": kind}
            if feed:
                cfg["feed_key"] = feed
            db.add(Source(
                name=_name_for(url),
                url=url,
                source_type=stype,
                scraping_method=ScrapingMethod.scrapy,
                status=SourceStatus.active,
                trust_score=9 if is_ct else (10 if stype == SourceType.regulator else 7),
                therapy_areas=[feed] if feed else None,
                crawl_frequency_minutes=30,
                rate_limit_per_minute=6,
                respect_robots_txt=True,
                crawl_batch_group=f"urllist_{kind}",
                scrapegraph_config=cfg,
            ))
            added += 1
        db.commit()

    print(
        f"import_url_list: added {added}, skipped {skipped} existing, "
        f"blocked {blocked} social/video/non-news."
    )


if __name__ == "__main__":
    target = (
        Path(sys.argv[1]) if len(sys.argv) > 1
        else Path(__file__).resolve().parent / "url_list.txt"
    )
    import_list(target)

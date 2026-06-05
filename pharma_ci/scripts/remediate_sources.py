"""One-off, idempotent source-health remediation (2026-06-05 audit).

Applies the disposition produced by the source-health deep-dive:

  * fix_url   — correct a moved/renamed URL, then re-activate
  * reset     — a source that recovered but stayed pinned in failed/degraded
  * restore   — re-enable a high-value direct RSS / listing source (validated)
  * proxy     — hard-blocked site: turn on residential proxy + full browser
  * archive   — pause a superseded / duplicate / dead legacy row (with a note)

Restored sources are validated live (RSS feeds must parse with entries; listing
pages must not 404) — a candidate that fails validation is archived instead of
left advertising a broken URL. Everything it activates/fixes gets a fresh crawl
enqueued; the self-healing recovery probe + failed→active reset (see
workers/crawl_tasks.py) take it from there.

Run inside the api / celery_worker container:

    python scripts/remediate_sources.py             # dry-run, prints the plan
    python scripts/remediate_sources.py --apply      # apply + trigger crawls
    python scripts/remediate_sources.py --apply --no-crawl
"""
from __future__ import annotations

import argparse
import sys

import feedparser
import httpx

from app.database import SessionLocal
from app.models.source import ScrapingMethod, Source, SourceStatus
from app.monitoring import evaluate

try:
    from crawler.pacing import pick_user_agent
except Exception:  # pragma: no cover - pacing is optional at import time
    def pick_user_agent() -> str:
        return (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"
        )

NOTE = "[remediated 2026-06-05]"

# ── Disposition map (keyed by the source's CURRENT url) ─────────────────────
# Each entry: (current_url, action, extra)
#   fix_url  -> extra = corrected url
#   restore  -> extra = "rss" | "http"  (which validator to use)
#   archive  -> extra = reason note
#   reset / proxy -> extra = None
DISPOSITIONS: list[tuple[str, str, str | None]] = [
    # Cat 1 — recovered but stuck failed (already succeeding)
    ("https://diabetes.org/about-us/newsroom", "reset", None),
    ("https://www.awmf.org/", "reset", None),
    # Cat 4 — thin-yield / DOM-change, working but over-flagged
    ("https://investors.gilead.com/events-and-presentations/default.aspx", "reset", None),
    ("https://www.boehringer-ingelheim.com/press/all-press-releases", "reset", None),
    # Cat 2 — moved / renamed URL
    # Beckley/atai: an active 'AtaiBeckley — Press Releases' (ir.ataibeckley.com)
    # already covers this. The marketing-site 'Announcements' pages 404 for the
    # crawler and are redundant. Archive (don't mutate the URL — that frees the
    # seed URL and the insert-only importer re-creates it on the next recreate).
    # Cover both the seed URL and the interim ataibeckley.com URL a prior run set.
    (
        "https://www.beckleypsytech.com/news/company-announcements",
        "archive",
        "duplicate; covered by active 'AtaiBeckley — Press Releases'",
    ),
    (
        "https://ataibeckley.com/news/company-announcements",
        "archive",
        "duplicate; covered by active 'AtaiBeckley — Press Releases'",
    ),
    # Pfizer IR events page 404s for the crawler and is redundant — Pfizer news
    # is covered by active 'Pfizer — Newsroom' + 'Pfizer — Press Releases'.
    # Archive both the seed URL and the interim URL a prior run set.
    (
        "https://investors.pfizer.com/Investors/Events--Presentations/default.aspx",
        "archive",
        "duplicate; covered by active 'Pfizer — Newsroom' + 'Pfizer — Press Releases'",
    ),
    (
        "https://investors.pfizer.com/Investors/Events--Presentations/",
        "archive",
        "duplicate; covered by active 'Pfizer — Newsroom' + 'Pfizer — Press Releases'",
    ),
    # Cat 2 — Inventiva low-value pages; news already covered by active
    # "Inventiva — Press Releases" (inventivapharma.com/press-releases/)
    (
        "https://inventivapharma.com/investors/investor-presentations/",
        "archive",
        "superseded by active 'Inventiva — Press Releases'",
    ),
    (
        "https://inventivapharma.com/investors/financial-calendar/",
        "archive",
        "low-value calendar; news covered by active 'Inventiva — Press Releases'",
    ),
    # Cat 3 — hard-blocked: proxy + force-browser (needs PROXY_POOL_ENABLED=true)
    ("https://www.ema.europa.eu/en/committees/committee-medicinal-products-human-use-chmp", "proxy", None),
    ("https://www.ema.europa.eu/en/committees/pharmacovigilance-risk-assessment-committee-prac", "proxy", None),
    ("https://www.nice.org.uk/guidance/ng49", "proxy", None),
    ("https://www1.racgp.org.au/newsgp/clinical", "proxy", None),
    ("https://journals.lww.com/hep/pages/currenttoc.aspx", "proxy", None),
    ("http://www.ddpharmatech.com/en/board/board.php?bo_table=press_en", "proxy", None),
    ("https://easlcampus.eu/easl-studio/season-9", "proxy", None),
    ("https://ir.aligos.com/news-releases", "proxy", None),
    # Cat 5 — big-pharma newsrooms, frozen by the deadlock; restore (validated)
    ("https://www.amgen.com/newsroom/press-releases", "restore", "http"),
    ("https://news.bms.com/news", "restore", "http"),
    ("https://www.jnj.com/latest-news", "restore", "http"),
    ("https://www.sanofi.com/en/media-room/press-releases", "restore", "http"),
    ("https://www.pmda.go.jp/english/news/index.html", "restore", "http"),
    ("https://www.roche.com/media/releases", "restore", "http"),
    # Cat 5 — duplicates of an active healthy source (news moved); archive
    ("https://investor.lilly.com/news-releases", "archive", "duplicate; covered by active 'Eli Lilly — Press Releases'"),
    ("https://www.merck.com/news/", "archive", "duplicate; covered by active 'Merck — News Releases'"),
    (
        "https://www.novonordisk.com/news-and-media/news-and-ir-materials/news-details.html",
        "archive",
        "duplicate; covered by active 'Novo Nordisk — Latest News'",
    ),
    # Cat 6 — legacy direct RSS feeds worth keeping; restore (validated)
    ("https://www.fiercepharma.com/rss/xml", "restore", "rss"),
    ("https://www.fiercebiotech.com/rss/xml", "restore", "rss"),
    ("https://endpts.com/feed/", "restore", "rss"),
    ("https://www.statnews.com/feed/", "restore", "rss"),
    ("https://www.biopharmadive.com/feeds/news/", "restore", "rss"),
    ("https://www.fda.gov/news-events/newsroom/press-announcements", "restore", "rss"),
    (
        "https://www.fda.gov/about-fda/contact-fda/stay-informed/rss-feeds/drug-approvals-and-databases/rss.xml",
        "restore",
        "rss",
    ),
    ("https://www.ema.europa.eu/en/news-events/news/rss", "restore", "rss"),
    ("https://www.who.int/feeds/entity/medicines/en/rss.xml", "restore", "rss"),
    (
        "https://www.gov.uk/search/news-and-communications.atom?keywords=medicine&organisations[]=medicines-and-healthcare-products-regulatory-agency",
        "restore",
        "rss",
    ),
    # Cat 6 — superseded / duplicate / paywalled / dead; archive
    ("https://api.fda.gov/drug/enforcement.json", "archive", "covered by dedicated openFDA connector"),
    ("https://efts.sec.gov/LATEST/search-index?q=pharmaceutical&forms=8-K", "archive", "covered by dedicated SEC EDGAR connector"),
    (
        "https://clinicaltrials.gov/api/rss?cond=MASH+-+Metabolic+Dysfunction-Associated+Steatohepatitis&dateField=LastUpdatePostDate",
        "archive",
        "covered by CT.gov connector + landscape sync",
    ),
    ("https://clinicaltrials.gov/ct2/results/rss.xml", "archive", "deprecated CT.gov endpoint; covered by connector"),
    ("http://freshrss-edge/i/?a=rss&get=a&nb=300&user=admin&token=mashintel20260519", "archive", "FreshRSS publisher path handles this"),
    ("https://feeds.reuters.com/reuters/healthNews", "archive", "Reuters retired this public feed"),
    ("https://www.globenewswire.com/RssFeed/industry/Biotechnology/Language/English", "archive", "covered by Google News + IR listing pages"),
    ("https://feed.businesswire.com/rss/home/?rss=G1&category=pharma_biotech", "archive", "covered by Google News + IR listing pages"),
    ("https://www.prnewswire.com/rss/news-releases-list.rss?category=PHM", "archive", "covered by Google News + IR listing pages"),
    ("https://pink.pharmaintelligence.informa.com/rss", "archive", "paywalled (Informa); needs subscription, not a crawl"),
]


def _validate_rss(url: str) -> tuple[bool, str]:
    try:
        resp = httpx.get(
            url,
            headers={"User-Agent": pick_user_agent(), "Accept": "application/rss+xml,application/xml,text/xml,*/*"},
            timeout=20.0,
            follow_redirects=True,
        )
        if resp.status_code >= 400:
            return False, f"http {resp.status_code}"
        feed = feedparser.parse(resp.text)
        n = len(feed.entries)
        return (n > 0, f"{n} entries" if n else "0 entries (not a live feed)")
    except Exception as exc:  # noqa: BLE001
        return False, f"error: {type(exc).__name__}"


def _validate_http(url: str) -> tuple[bool, str]:
    """200/redirect → ok; 404 → dead; block/timeout → treat as ok (let the
    stealth crawler + proxy handle it rather than archiving a live page)."""
    try:
        resp = httpx.get(
            url,
            headers={"User-Agent": pick_user_agent()},
            timeout=20.0,
            follow_redirects=True,
        )
        if resp.status_code == 404:
            return False, "http 404 (dead)"
        if resp.status_code in (401, 403, 406, 429, 503):
            return True, f"http {resp.status_code} (blocked — crawler/proxy will handle)"
        if resp.status_code >= 500:
            return True, f"http {resp.status_code} (server error — retry later)"
        return True, f"http {resp.status_code}"
    except Exception as exc:  # noqa: BLE001
        return True, f"error: {type(exc).__name__} (let crawler retry)"


def _set_force_browser(source: Source) -> None:
    cfg = dict(source.scrapegraph_config or {})
    cfg["force_browser"] = True
    source.scrapegraph_config = cfg  # reassign so SQLAlchemy flags the change


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true", help="commit changes (default: dry-run)")
    ap.add_argument("--no-crawl", action="store_true", help="don't enqueue crawls after applying")
    args = ap.parse_args()

    apply = args.apply
    mode = "APPLY" if apply else "DRY-RUN"
    print(f"=== Source remediation [{mode}] ===\n")

    to_crawl: list[str] = []
    counts = {"reset": 0, "fix_url": 0, "restore": 0, "proxy": 0, "archive": 0, "missing": 0, "skipped": 0}

    with SessionLocal() as db:
        before = evaluate(db)["counts"]

        for url, action, extra in DISPOSITIONS:
            src = db.query(Source).filter(Source.url == url).one_or_none()
            if src is None:
                print(f"  [MISSING] {action:8} {url}")
                counts["missing"] += 1
                continue

            label = f"{action:8} {src.name[:42]:42}"

            if action == "reset":
                if apply:
                    src.status = SourceStatus.active
                    src.consecutive_failures = 0
                to_crawl.append(str(src.id))
                counts["reset"] += 1
                print(f"  [OK]    {label} -> active (reset)")

            elif action == "fix_url":
                clash = db.query(Source).filter(Source.url == extra, Source.id != src.id).first()
                if clash is not None:
                    print(f"  [SKIP]  {label} -> {extra} (URL already exists on another row)")
                    counts["skipped"] += 1
                    continue
                if apply:
                    src.url = extra
                    src.status = SourceStatus.active
                    src.consecutive_failures = 0
                to_crawl.append(str(src.id))
                counts["fix_url"] += 1
                print(f"  [OK]    {label} -> active, url={extra}")

            elif action == "proxy":
                if apply:
                    src.requires_proxy = True
                    _set_force_browser(src)
                to_crawl.append(str(src.id))
                counts["proxy"] += 1
                print(f"  [OK]    {label} -> requires_proxy+force_browser (needs PROXY_POOL_ENABLED)")

            elif action == "restore":
                ok, detail = (_validate_rss if extra == "rss" else _validate_http)(src.url)
                if ok:
                    if apply:
                        src.status = SourceStatus.active
                        src.consecutive_failures = 0
                    to_crawl.append(str(src.id))
                    counts["restore"] += 1
                    print(f"  [OK]    {label} -> active  ({detail})")
                else:
                    if apply:
                        src.status = SourceStatus.paused
                        src.notes = f"{NOTE} archived: failed validation ({detail})"
                    counts["archive"] += 1
                    print(f"  [DEAD]  {label} -> archived  ({detail})")

            elif action == "archive":
                if apply:
                    src.status = SourceStatus.paused
                    src.notes = f"{NOTE} archived: {extra}"
                counts["archive"] += 1
                print(f"  [OK]    {label} -> archived ({extra})")

        if apply:
            db.commit()

        after = evaluate(db)["counts"]

    print("\n--- Summary ---")
    for k, v in counts.items():
        if v:
            print(f"  {k:8}: {v}")
    print(f"\n  health counts before: {before}")
    print(f"  health counts after:  {after}")

    if apply and not args.no_crawl and to_crawl:
        from workers.crawl_tasks import crawl_source

        print(f"\nEnqueuing {len(to_crawl)} crawls (staggered)…")
        for i, sid in enumerate(to_crawl):
            crawl_source.apply_async((sid,), countdown=i * 4, queue="crawl")
        print("  done — watch source_crawl_runs / GET /source-health for results.")
    elif not apply:
        print(f"\n(dry-run) would enqueue {len(to_crawl)} crawls. Re-run with --apply.")

    return 0


if __name__ == "__main__":
    sys.exit(main())

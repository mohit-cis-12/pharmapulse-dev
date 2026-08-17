"""An OPML is a list of FEEDS, and a tracked trial must be able to raise an alert.

Two loading gaps measured on production 2026-08-17, both silent:

* A curated OPML (`KRAS monitoring.opml`, 186 feeds) had never been imported — **zero**
  `news.google.com` sources existed anywhere on the platform, and neither the KRAS-scoped
  ClinicalTrials.gov RSS nor the EU CTIS RSS was present. The only existing loader,
  `import_sources_csv`, hardcodes ``scraping_method=scrapy``, which would point the HTML listing
  spider at an RSS document.
* **Not one active keyword rule on the platform contained an NCT number**, while the analyst's
  workbook carried 142 trial IDs, all High priority. Their priorities existed only in the
  spreadsheet, so no trial could ever alert.

The fixtures below pin the two things that make those loads correct rather than merely present:
the fetch METHOD (wrong method = a source that is polled but yields nothing) and the rule SHAPE
(one rule per trial, so `article_feeds.matched_rule_id` identifies WHICH trial matched).

Static + unit: no database, no network.

    docker compose -p pharmaci_staging run --rm --no-deps api python tests/test_opml_and_trial_rules.py
"""
from __future__ import annotations

import csv
import sys
import tempfile
from pathlib import Path

from app.models.source import ScrapingMethod, SourceType
from scripts.import_opml import classify, parse_opml
from scripts.load_trial_id_rules import read_rows, slug_for

FAILURES: list[str] = []

_OPML = """<?xml version="1.0"?><opml version="1.0"><body>
<outline text="KRAS">
  <outline text="Medigene" type="rss" xmlUrl="https://news.google.com/rss/search?q=Medigene"/>
  <outline text="BMS newsroom" type="rss" xmlUrl="https://www.bms.com/media/press-releases.html"/>
</outline>
<outline text="CT update">
  <outline text="CT.gov KRAS" type="rss" xmlUrl="https://clinicaltrials.gov/api/rss?term=KRAS"/>
</outline>
<outline text="EU">
  <outline text="EU Update" type="rss"
     xmlUrl="https://euclinicaltrials.eu/ctis-public-api/rss/updates.rss?x=1"/>
</outline>
</body></opml>"""


def check(name: str, cond: bool, detail: str = "") -> None:
    print(f"  [{'PASS' if cond else 'FAIL'}] {name}" + (f"  ({detail})" if detail else ""))
    if not cond:
        FAILURES.append(name)


def main() -> int:
    print("-- an OPML entry is a FEED, so it must not be handed to the listing spider --")
    m, t, rec = classify("https://news.google.com/rss/search?q=Medigene")
    check("a Google News feed is fetched as RSS", m is ScrapingMethod.rss,
          "as scrapy the listing spider would parse XML as a web page")
    check("...and typed as news", t is SourceType.news)
    m, t, rec = classify("https://clinicaltrials.gov/api/rss?term=KRAS")
    # Found on staging, not by reading code: routed to the RSS spider this feed yields
    # `clinicaltrials.gov/study/NCT…` links, and those pages are a JavaScript SPA whose HTML holds
    # ~24 words — 10 raw documents, every one extraction_status=failed at http 200, 0 articles.
    # listing_spider sends ANY clinicaltrials.gov URL to the CT.gov API instead, which reads the
    # same `?term=` the OPML carries and returns structured studies.
    check("a CT.gov feed goes to the API path, NOT the RSS spider",
          m is ScrapingMethod.scrapy,
          "the study pages are a JS SPA; scraping them yields ~24 words and no article")
    check("...and is typed clinical", t is SourceType.clinical)
    check("a trial registry gets the wider look-back", rec == 168,
          f"{rec}h — registries publish in bursts, a 72h window misses a quiet week")
    m, t, _ = classify("https://euclinicaltrials.eu/ctis-public-api/rss/updates.rss?x=1")
    check("the EU CTIS RSS endpoint is RSS + clinical",
          m is ScrapingMethod.rss and t is SourceType.clinical,
          "the source already on production points at the HTML search page and yields 0 articles")
    m, t, _ = classify("https://www.bms.com/media/press-releases.html")
    check("a plain HTML listing stays scrapy", m is ScrapingMethod.scrapy,
          "not everything in an OPML is a feed document")

    print("\n-- the OPML parser finds every feed, whatever folder it sits in --")
    with tempfile.TemporaryDirectory() as td:
        p = Path(td) / "t.opml"
        p.write_text(_OPML, encoding="utf-8")
        entries = parse_opml(p)
        check("all 4 feeds are found across 3 folders", len(entries) == 4, f"{len(entries)}")
        urls = {e["url"] for e in entries}
        check("the CT.gov feed is not lost in a nested folder",
              any("clinicaltrials.gov" in u for u in urls))
        check("the EU CTIS feed is not lost either",
              any("euclinicaltrials.eu" in u for u in urls),
              "these two are the entire trial coverage the analyst curated")
        check("folders are recorded for provenance",
              any(e["folder"] for e in entries))
        check("an outline with no xmlUrl is not imported as a source",
              all(e["url"].startswith("http") for e in entries),
              "folder nodes are containers, not feeds")

    print("\n-- one rule PER TRIAL, with a stable identity --")
    check("the same trial always yields the same slug",
          slug_for("KRAS", "NCT07023731") == slug_for("KRAS", "NCT07023731"),
          "so a re-run updates in place instead of duplicating")
    check("two trials never collide", slug_for("KRAS", "NCT01") != slug_for("KRAS", "NCT02"))
    check("the same trial on two feeds is two rules",
          slug_for("KRAS", "NCT07023731") != slug_for("AML", "NCT07023731"),
          "a trial can be tracked by more than one indication at different priorities")
    check("the slug fits the column", len(slug_for("KRAS", "N" * 80)) <= 64,
          "keyword_rules.slug is VARCHAR(64)")

    print("\n-- the reader accepts real registry IDs and REPORTS the rest --")
    with tempfile.TemporaryDirectory() as td:
        p = Path(td) / "t.csv"
        with p.open("w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh)
            w.writerow(["trial_id", "other", "priority", "group"])
            w.writerow(["NCT07023731", "", "high", "3"])
            w.writerow(["nct05382559", "", "MEDIUM", ""])       # case + missing group
            w.writerow(["2024-500123-11", "", "low", "2"])      # EU CTIS number
            w.writerow(["ISRCTN12345", "", "", ""])             # no priority
            w.writerow(["NCT07023731", "", "low", "1"])         # duplicate
            w.writerow(["not-a-trial", "", "high", "1"])        # junk
            w.writerow(["", "", "high", "1"])                   # empty
        rows, bad = read_rows(p)
        ids = [r["trial_id"] for r in rows]
        check("valid IDs are kept and upper-cased", "NCT05382559" in ids, f"{ids}")
        check("an EU CTIS number is a valid trial ID", "2024-500123-11" in ids)
        check("an ISRCTN is a valid trial ID", "ISRCTN12345" in ids)
        check("a duplicate is collapsed", ids.count("NCT07023731") == 1)
        check("junk is REJECTED, not loaded", "NOT-A-TRIAL" not in ids and len(bad) == 1,
              "a malformed ID makes a rule that can never match — invisible, not noisy")
        by = {r["trial_id"]: r for r in rows}
        check("priority is normalised", by["NCT05382559"]["priority"] == "medium")
        check("a missing priority defaults to high", by["ISRCTN12345"]["priority"] == "high",
              "the analyst listed it deliberately; the safe default is to surface it")
        check("a missing group defaults to 1", by["NCT05382559"]["group_no"] == 1)
        check("group is clamped to 1-4", all(1 <= r["group_no"] <= 4 for r in rows))

    print("\n-- neither loader writes without being asked --")
    for rel in ("scripts/import_opml.py", "scripts/load_trial_id_rules.py"):
        src = (Path(__file__).resolve().parent.parent / rel).read_text(encoding="utf-8")
        check(f"{rel} is dry-run by default", '"--apply"' in src and "if args.apply" in src)
        check(f"{rel} refuses an unregistered feed", "get_enabled_keys" in src,
              "loading unscoped sources routes their articles nowhere")
    opml_src = (Path(__file__).resolve().parent.parent / "scripts/import_opml.py").read_text(
        encoding="utf-8")
    check("import_opml writes the AUTHORITATIVE source_feeds plane too",
          "SourceFeed(" in opml_src,
          "without it a non-MASH/AUD/ALD source falls back to the legacy KNOWN_FEEDS gate")

    print(f"\n{'FAILED: ' + '; '.join(FAILURES) if FAILURES else 'curated monitoring can actually be loaded'}")
    return 1 if FAILURES else 0


if __name__ == "__main__":
    sys.exit(main())

"""Turn a Chrome/Netscape bookmark export into an analyst-editable sources CSV.

Reads one or more exported bookmark HTML files, walks their folder tree, dedupes
links across all inputs, and sorts every link into one of three buckets by its URL:

  * LOAD   — real monitorable sites (company PR/IR, news wires, regulators,
             guidelines, SEC/pipeline, product pages) -> written to the CSV.
  * DEFER  — search / query STRINGS (Google/Bing search, PubMed, ClinicalTrials.gov
             query URLs): not sites, belong to the keyword-rule / search-string
             workstream -> listed in the report, NOT in the CSV.
  * SKIP   — social / video the crawler can't monitor (X/Twitter, LinkedIn,
             YouTube, Facebook, Instagram, iSpot.tv): -> listed in the report.

The CSV columns match scripts/import_sources_csv.py (url, name, feed_key,
source_type, trust_score, recency_hours, force_browser). source_type / trust /
recency are inferred from the URL host and the bookmark folder. Nothing about the
result is hardcoded into the platform — it's a plain CSV an analyst edits, then
imports; the loaded rows are then editable in the Source Manager UI.

Run with:
  python scripts/parse_bookmarks_to_sources_csv.py \
      --feed BC_HRP --out scripts/breast_cancer_sources.csv \
      --report scripts/breast_cancer_sources.report.md \
      "a.html" "b.html"
"""
from __future__ import annotations

import argparse
import csv
import html
from html.parser import HTMLParser
from urllib.parse import urlparse

# ── URL classification sets ────────────────────────────────────────────────────
SOCIAL_VIDEO = (
    "twitter.com", "x.com", "mobile.twitter.com", "linkedin.com", "lnkd.in",
    "youtube.com", "youtu.be", "m.youtube.com", "facebook.com", "fb.com",
    "fb.watch", "instagram.com", "ispot.tv", "vimeo.com", "tiktok.com", "t.co",
    "threads.net", "weibo.com", "pinterest.com",
)
SEARCH_HOSTS = (
    "bing.com", "duckduckgo.com", "pubmed.ncbi.nlm.nih.gov", "scholar.google",
    "patents.google.com", "search.marginalia.nu",
)
# Genuine non-sources: utility tools and auth-walled admin pages. Reported, not loaded.
JUNK_HOSTS = ("xml-sitemaps.com", "sciqst.com", "eazeeview.com")
JUNK_PATH = (
    "/admin", "admin_panel", "/login", "/signin", "/sign-in", "dashboard.php",
    "/wp-admin", "/wp-login",
)
REGULATOR_HOSTS = (
    "fda.gov", "ema.europa.eu", "mhra.gov.uk", "pmda.go.jp", "hc-sc.gc.ca",
    "canada.ca", "tga.gov.au", "swissmedic.ch", "nmpa.gov.cn", "cdsco.gov.in",
    "who.int", "ec.europa.eu", "nice.org.uk", "nccn.org", "easl.eu", "aasld.org",
    "asco.org", "esmo.org", "sabcs.org",
)
NEWS_HINTS = (
    "fierce", "endpts", "endpoints.news", "statnews", "biopharmadive", "biospace",
    "businesswire", "prnewswire", "globenewswire", "accesswire", "newsfilecorp",
    "pharmavoice", "medscape", "onclive", "targetedonc", "cancernetwork",
    "cancertherapyadvisor", "healio", "hcplive", "ajmc", "firstwordpharma",
    "biocentury", "pmlive", "pharmatimes", "mixonline", "stocktitan", "investing.com",
    "marketwatch", "reuters", "bloomberg", "seekingalpha", "benzinga", "yahoo.com",
    "pharmexec", "drugdiscovery", "biopharma-reporter", "pharmaphorum",
)


class _BookmarkParser(HTMLParser):
    """Walk the Netscape bookmark tree, tracking the folder stack so each link
    carries its nearest folder name."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.stack: list[str | None] = []
        self.pending: str | None = None
        self._in_h3 = False
        self._h3 = ""
        self._in_a = False
        self._href: str | None = None
        self._atext = ""
        self.links: list[tuple[str, str, str]] = []  # (folder, text, href)

    def handle_starttag(self, tag, attrs):
        if tag == "h3":
            self._in_h3, self._h3 = True, ""
        elif tag == "dl":
            self.stack.append(self.pending)
            self.pending = None
        elif tag == "a":
            href = dict(attrs).get("href")
            if href:
                self._in_a, self._href, self._atext = True, href, ""

    def handle_endtag(self, tag):
        if tag == "h3":
            self._in_h3 = False
            self.pending = self._h3.strip()
        elif tag == "dl":
            if self.stack:
                self.stack.pop()
        elif tag == "a" and self._in_a:
            folder = next((f for f in reversed(self.stack) if f), "(root)")
            self.links.append((folder, html.unescape(self._atext.strip()),
                               html.unescape(self._href or "")))
            self._in_a, self._href = False, None

    def handle_data(self, data):
        if self._in_h3:
            self._h3 += data
        elif self._in_a:
            self._atext += data


def _norm(url: str) -> str:
    p = urlparse(url)
    host = (p.hostname or "").lower()
    path = p.path.rstrip("/") or "/"
    q = f"?{p.query}" if p.query else ""
    return f"{host}{path}{q}"


def _bucket(host: str, path: str, query: str, folder: str) -> str:
    h = host.lower()
    if any(j in h for j in JUNK_HOSTS) or any(j in path.lower() for j in JUNK_PATH):
        return "exclude"
    if any(s == h or h.endswith("." + s) or h == s for s in SOCIAL_VIDEO):
        return "skip"
    if h.startswith("google.") or h.endswith(".google.com") or h == "google.com" or h == "news.google.com":
        if "/search" in path or "q=" in query or "alerts" in path:
            return "defer"
    if any(s in h for s in SEARCH_HOSTS):
        return "defer"
    if "clinicaltrials.gov" in h:
        return "defer"   # CT.gov query URLs are part of the strings workstream
    return "load"


def _source_type(host: str, path: str, folder: str) -> str:
    h, f = host.lower(), folder.lower()
    if any(r in h for r in REGULATOR_HOSTS):
        return "regulator"
    if any(n in h for n in NEWS_HINTS):
        return "news"
    if ("investor" in f or "sec filing" in f or h.startswith(("ir.", "investor.", "investors."))
            or any(seg in path.lower() for seg in ("/investor", "/sec-filing", "/financial", "/sec/"))):
        return "investor"
    if "news wire" in f:
        return "news"
    if "regulator" in f or "guideline" in f:
        return "regulator"
    return "company"


_TRUST = {"regulator": 10, "news": 6, "investor": 8, "company": 8, "clinical": 9}
_RECENCY = {"regulator": 168, "news": 72, "investor": 72, "company": 72, "clinical": 168}


def main() -> int:
    ap = argparse.ArgumentParser(description="Bookmark export -> sources CSV + report.")
    ap.add_argument("inputs", nargs="+", help="bookmark HTML export file(s)")
    ap.add_argument("--feed", required=True, help="feed_key to scope every source to (e.g. BC_HRP)")
    ap.add_argument("--out", required=True, help="output CSV path")
    ap.add_argument("--report", required=True, help="output report (markdown) path")
    args = ap.parse_args()

    raw: list[tuple[str, str, str]] = []
    for path in args.inputs:
        with open(path, encoding="utf-8") as fh:
            p = _BookmarkParser()
            p.feed(fh.read())
            raw.extend(p.links)

    # Dedupe across all inputs by normalized URL; keep the first non-empty name.
    seen: dict[str, dict] = {}
    for folder, text, href in raw:
        if not href.lower().startswith("http"):
            continue
        key = _norm(href)
        if key in seen:
            if not seen[key]["name"] and text:
                seen[key]["name"] = text
            continue
        u = urlparse(href)
        host, path_, query = (u.hostname or ""), u.path, (u.query or "")
        bucket = _bucket(host, path_, query, folder)
        seen[key] = {
            "url": href, "name": text, "folder": folder, "host": host,
            "path": path_, "bucket": bucket,
        }

    load, defer, skip, exclude = [], [], [], []
    _bin = {"load": load, "defer": defer, "skip": skip, "exclude": exclude}
    for r in seen.values():
        _bin[r["bucket"]].append(r)

    # ── write the CSV (LOAD bucket) ─────────────────────────────────────────────
    load.sort(key=lambda r: (r["folder"].lower(), r["host"]))
    with open(args.out, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["url", "name", "feed_key", "source_type", "trust_score",
                    "recency_hours", "force_browser"])
        for r in load:
            st = _source_type(r["host"], r["path"], r["folder"])
            name = (r["name"] or r["host"])[:160]
            w.writerow([r["url"], name, args.feed, st, _TRUST[st], _RECENCY[st], ""])

    # ── write the report (DEFER + SKIP) ─────────────────────────────────────────
    def _by_type(rows):
        c: dict[str, int] = {}
        for r in rows:
            st = _source_type(r["host"], r["path"], r["folder"])
            c[st] = c.get(st, 0) + 1
        return c

    def _by_host(rows, n=0):
        c: dict[str, int] = {}
        for r in rows:
            c[r["host"]] = c.get(r["host"], 0) + 1
        items = sorted(c.items(), key=lambda kv: (-kv[1], kv[0]))
        return items[:n] if n else items

    lines = [
        f"# Breast Cancer bookmark import — report ({args.feed})", "",
        f"- Total unique links: **{len(seen)}**",
        f"- LOAD (written to CSV): **{len(load)}**  → `{args.out}`",
        f"- DEFER (search/query strings — next step): **{len(defer)}**",
        f"- SKIP (social/video — unsupported by crawler): **{len(skip)}**",
        f"- EXCLUDE (tools / admin pages — not monitorable): **{len(exclude)}**", "",
        "## LOAD — source_type breakdown",
    ]
    for st, n in sorted(_by_type(load).items(), key=lambda kv: -kv[1]):
        lines.append(f"- {st}: {n}")
    lines += ["", "## DEFER — search/query STRINGS (hold for the strings step)"]
    for hostn, n in _by_host(defer):
        lines.append(f"- {hostn}: {n}")
    lines += ["", "<details><summary>defer URLs</summary>", ""]
    for r in sorted(defer, key=lambda r: r["host"]):
        lines.append(f"- {r['url']}")
    lines += ["", "</details>", "", "## SKIP — social/video (need external tooling)"]
    for hostn, n in _by_host(skip):
        lines.append(f"- {hostn}: {n}")
    lines += ["", "<details><summary>skip URLs</summary>", ""]
    for r in sorted(skip, key=lambda r: r["host"]):
        lines.append(f"- {r['url']}")
    lines += ["", "</details>", "", "## EXCLUDE — tools / admin pages (not monitorable)"]
    for r in sorted(exclude, key=lambda r: r["host"]):
        lines.append(f"- {r['url']}")
    lines += [""]
    with open(args.report, "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines))

    print(f"parse_bookmarks: {len(seen)} unique links -> "
          f"LOAD {len(load)} (CSV), DEFER {len(defer)}, SKIP {len(skip)}, "
          f"EXCLUDE {len(exclude)} (report).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

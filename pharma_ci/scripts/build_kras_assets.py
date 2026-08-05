# INIT-CHAIN: no — a developer-machine transform, not a container step. It reads the
# client's Keywords.xlsx and bookmark export, which are deliberately NOT in the repo, so
# it could never run during init. Its OUTPUT (scripts/kras_config/*) is committed and is
# what the container-side loaders consume.
"""Build the KRAS monitoring pack from the client hand-off files.

Pure transform — no DB, no network. Turns the analyst's Excel / bookmark export into
the exact file shapes the existing BC_HRP-pattern loaders already consume, so KRAS
onboards through `load_keyword_rules_from_assets.py`, `load_query_sources_from_assets.py`,
`load_competition_groups_from_assets.py`, `load_entity_aliases_from_assets.py` and
`import_sources_csv.py` with no changes to any of them.

Three outputs, each independent:

  --keywords Keywords.xlsx [--g12c g12c_assets_manual.json] --out assets.json
  --bookmarks bookmarks.html --out kras_sources.csv
  --keywords Keywords.xlsx --nct-watchlist kras_nct_watchlist.txt

DISCOVERY VARIANTS
------------------
One Excel row is not one monitor. Each *named* asset becomes two records — the asset
alone (broad recall) and the asset qualified by its company (precision) — and each
distinct *company* becomes one company-only record guarded by RAS vocabulary, which
catches pipeline news naming no specific asset and is the only monitor possible for
the 40 rows whose asset name is still undisclosed.

The company-only record is keyed on the COMPANY, not the asset: its query is identical
for every asset a company owns, so emitting it per-asset would compile to byte-identical
Google URLs fetched several times over. Deduplicating costs no coverage.

Every record needs a distinct ``asset`` field: the loader's idempotency slug is an md5
of that literal string (`load_keyword_rules_from_assets.py:97-105`), so two records
sharing it collide and the second is silently skipped.

TERM HYGIENE
------------
Bare ``RAS`` is never emitted. In cardiology and nephrology RAS is the renin-angiotensin
system, and ``RAS inhibitor`` there means an ACE inhibitor or ARB — the same bare-acronym
homonym that starved a feed once already. Bare ``KRAS``/``RAS`` would also be dropped
anyway by the loader's `_is_asset_like` (no digit, no hyphen, under 6 chars), silently
narrowing the compiled query. Both appear only inside compound phrases.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
import sys
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlparse

FEED_KEY = "KRAS"

# Guarded RAS vocabulary for company-only monitors.
#
# Every term must survive the loader's `_is_asset_like` filter (digit, hyphen, or >= 6
# chars), because _parse_google puts this first OR-group into the rule's `asset` column
# and build_query compiles the query from the POST-filter terms. A term the loader drops
# therefore never reaches Google either — it is deleted from discovery, silently. That is
# why bare "KRAS" (4 chars, no digit, no hyphen) cannot live here; it goes in the MoA
# sweep rule instead, which writes to the `indication` column the filter never touches.
#
# Bare "RAS" stays forbidden everywhere: in cardiology/nephrology it is the
# renin-angiotensin system and "RAS inhibitor" means an ACE inhibitor or ARB.
GUARD_TERMS = [
    "KRAS mutation", "KRAS-mutant", "KRAS mutant", "KRAS inhibitor", "KRAS degrader",
    "Pan-KRAS", "Pan-RAS", "Multi-RAS", "RAS pathway", "RAS-mutant", "RAS inhibitor",
    "RAS(ON)",
    # Codons. The pack tracked only G12D/G12C, but the deck follows G12V programs
    # (RMC-5127, AFNT-211, ANOC-001/002) and G13D/Q61 arise in CRC. All carry a digit,
    # so all survive the asset filter.
    "G12C", "G12D", "G12V", "G12A", "G12S", "G12R", "G13D", "Q61H", "Q61K",
]

# PubMed clamp — UNQUOTED and MeSH-aware on purpose.
#
# Quoting a term switches PubMed's Automatic Term Mapping OFF, so the previous quoted
# clamp was NARROWER than the asset query it was guarding: no MeSH expansion, no
# plural/British handling ("solid tumor" could not reach "solid tumours"), and "KRAS"
# could not reach the tokenised "K-Ras". A clamp that silently narrows recall is worse
# than no clamp at all.
PUBMED_CLAMP = (
    '(KRAS OR "Proto-Oncogene Proteins p21(ras)"[MeSH Terms] OR G12C OR G12D OR G12V '
    'OR Q61H OR "RAS pathway" OR pancreatic neoplasms[MeSH Terms] '
    'OR colorectal neoplasms[MeSH Terms] OR "carcinoma, non-small-cell lung"[MeSH Terms])'
)

# Netscape-bookmark folders whose links are query strings or unfetchable, not sources.
SOCIAL_HOSTS = {"x.com", "twitter.com", "linkedin.com", "youtube.com", "facebook.com",
                "vimeo.com", "ispot.tv", "www.ispot.tv"}
QUERY_HOSTS = {"google.com", "www.google.com", "pubmed.ncbi.nlm.nih.gov",
               "clinicaltrials.gov", "classic.clinicaltrials.gov", "www.clinicaltrials.gov"}
CTIS_HOSTS = {"euclinicaltrials.eu", "www.euclinicaltrials.eu"}

INVESTOR_HINTS = ("investor", "investors", "/ir/", "ir.", "sec.gov", "q4cdn", "shareholder")
REGULATOR_HINTS = ("fda.gov", "ema.europa.eu", "nmpa.gov.cn", "gov.uk", "pmda.go.jp",
                   "canada.ca", "tga.gov.au", "ec.europa.eu", "nccn.org")
NEWS_HINTS = ("fiercebiotech", "fiercepharma", "endpts", "biopharmadive", "statnews",
              "reuters", "globenewswire", "prnewswire", "businesswire", "streetinsider",
              "pharmaphorum", "oncologypipeline", "onclive")


# ---------------------------------------------------------------- shared helpers

def _slug(text: str, prefix: str = "asset") -> str:
    """Mirror of load_keyword_rules_from_assets._slugify — for the collision self-check."""
    base = re.sub(r"[^a-z0-9]+", "-", (text or "").lower()).strip("-")[:40] or "x"
    return f"{prefix}-{base}-{hashlib.md5((text or '').encode('utf-8')).hexdigest()[:6]}"


def _straighten(s: str) -> str:
    """Normalise smart quotes. The client's keyword blob mixes U+201C/U+201D into
    otherwise straight-quoted booleans, and the loader's quoted-term regex only matches
    straight quotes — so a curly pair silently drops that term."""
    return (s or "").replace("“", '"').replace("”", '"').replace("’", "'")


def _split_multi(cell) -> list[str]:
    """Semicolon-separated cell -> clean list, order preserved, case-insensitively deduped."""
    seen: set[str] = set()
    out: list[str] = []
    for part in str(cell or "").split(";"):
        p = _straighten(part).strip()
        if p and p.lower() not in seen:
            seen.add(p.lower())
            out.append(p)
    return out


def _or_group(terms: list[str]) -> str:
    return "(" + " OR ".join(f'"{t}"' for t in terms) + ")" if terms else ""


# A drug code written three ways: ASP3082 / ASP-3082 / ASP 3082. Publishers pick one and
# the client's alias lists are inconsistent about which — 18 of 170 rows are missing at
# least one form. Matching is literal + word-boundary (query_builder._term_pattern), so a
# missing form is a hard miss, and generating them costs no extra query, only a longer
# OR-group.
_CODE_RE = re.compile(r"^([A-Za-z]{2,8})[\s\-]?(\d{2,7}[A-Za-z]?)$")


def _expand_code_forms(aliases: list[str]) -> list[str]:
    """Add the hyphen / space / concatenated siblings of any code-like alias."""
    out = list(aliases)
    have = {a.lower() for a in out}
    for a in aliases:
        m = _CODE_RE.match(a.strip())
        if not m:
            continue
        stem, num = m.group(1), m.group(2)
        for v in (f"{stem}{num}", f"{stem}-{num}", f"{stem} {num}"):
            if v.lower() not in have:
                have.add(v.lower())
                out.append(v)
    return out


# Legal/administrative suffixes and spreadsheet annotations. The Excel cell carries the
# registered name; headlines use the short form, and _term_pattern re.escapes the literal,
# so "Duality Biologics (Suzhou) Co., Ltd." can never match a press release. Emit both.
_LEGAL = re.compile(
    r"\s*[,(]?\s*(?:Co\.|Corp\.?|Inc\.?|Ltd\.?|LLC|GmbH|A/S|Pte|Pty|S\.A\.?|AB|AG|N\.V\.)\b.*$",
    re.I,
)
_PAREN = re.compile(r"\s*\([^)]*\)")

# Companies whose stored token cannot match real text at all, or whose press name differs
# beyond what the generic rules above recover. Verified individually against the deck.
_PRESS_ALIASES: dict[str, list[str]] = {
    "universities of minho and lisbon": ["University of Minho", "University of Lisbon"],
    "jazz pharma(acquired from redx pharma)": ["Jazz Pharmaceuticals"],
    "icahn school of medicine at mount sinai": ["Mount Sinai"],
    "sidney kimmel comprehensive cancer center at johns hopkins": ["Johns Hopkins"],
    "vcu massey comprehensive cancer center": ["VCU Massey"],
    "m.d. anderson cancer center": ["MD Anderson"],
    "duality biologics (suzhou) co., ltd.": ["DualityBio", "Duality Biologics"],
    "vrisetx": ["VRise Therapeutics"],
    "tyligand bioscience": ["Tyligand Pharma"],
}


def _press_names(company: str) -> list[str]:
    """Every written form of a company name that a publisher might actually use."""
    # Collapse whitespace BEFORE the alias lookup: several stored tokens carry a double
    # space, and a key that still contains one would never match the table.
    c = re.sub(r"\s+", " ", _straighten(company)).strip()
    out = [c]
    for extra in _PRESS_ALIASES.get(c.lower(), []):
        out.append(extra)
    short = _LEGAL.sub("", _PAREN.sub("", c)).strip(" ,-")
    if short and short.lower() != c.lower():
        out.append(short)
    seen: set[str] = set()
    cand: list[str] = []
    for t in out:
        # A double space is unmatchable once re.escape'd; collapse before emitting.
        t = re.sub(r"\s+", " ", t).strip()
        if t and t.lower() not in seen:
            seen.add(t.lower())
            cand.append(t)
    # Drop forms a publisher would never print — a parenthetical annotation, a trailing
    # legal suffix — but only while a matchable sibling survives. Emitting the raw legal
    # name alongside a clean one just wastes OR-group length on a term that cannot hit.
    matchable = [t for t in cand if "(" not in t and not t.rstrip().endswith(".")]
    return matchable or cand[:1]


def _norm_priority(v) -> str:
    p = str(v or "").strip().lower()
    return p if p in ("high", "medium", "low") else "medium"


def _record(asset: str, company: str, priority: str, google: str, pubmed: str,
            ct: str, moa: str = "", notes: str = "", source_files: str = "") -> dict:
    """assets.json record. Only asset/company/priority/*_string are read by the loaders;
    the rest is provenance the loaders ignore but a human auditor needs."""
    return {
        "asset": asset,
        "company": company,
        "priority": priority,
        "google_string": google,
        "pubmed_string": pubmed,
        "ct_keyword_string": ct,
        "biomarker": "",
        "esrm": "",
        "phase": "",
        "moa": moa,
        "modality": "",
        "indication": "",
        "src1": "", "src2": "", "src3": "", "src4": "", "src5": "",
        "source_files": source_files,
        "notes": notes,
    }


# ---------------------------------------------------------------- assets.json

_PRIORITY_RANK = {"high": 3, "medium": 2, "low": 1}


def _merge_duplicates(rows: list[dict]) -> tuple[list[dict], list[str]]:
    """Collapse rows repeating the same asset. The client's sheet lists a few assets
    twice — same drug, same company, aliases reordered and sometimes a different
    priority. Merging (union the aliases and companies, keep the strongest priority)
    preserves every term; dropping either row would lose one."""
    merged: dict[str, dict] = {}
    notes: list[str] = []
    for e in rows:
        key = re.sub(r"[^a-z0-9]", "", e["aliases"][0].lower()) if e["aliases"] else ""
        if not key:
            continue
        prev = merged.get(key)
        if prev is None:
            merged[key] = e
            continue
        notes.append(f"{e['aliases'][0]} (rows {prev['row']} + {e['row']})")
        for a in e["aliases"]:
            if a.lower() not in {x.lower() for x in prev["aliases"]}:
                prev["aliases"].append(a)
        for c in e["companies"]:
            if c.lower() not in {x.lower() for x in prev["companies"]}:
                prev["companies"].append(c)
        if _PRIORITY_RANK.get(e["priority"], 0) > _PRIORITY_RANK.get(prev["priority"], 0):
            prev["priority"] = e["priority"]
    return list(merged.values()), notes


def _read_excel_assets(path: Path) -> tuple[list[dict], list[dict], list[str]]:
    """(named, undisclosed, merge_notes) from the KRAS sheet. Row 1 is the header;
    row 2 is a reference keyword blob, not an asset."""
    import openpyxl

    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    ws = wb["KRAS"]
    named: list[dict] = []
    undisclosed: list[dict] = []
    for idx, row in enumerate(ws.iter_rows(min_row=3, values_only=True), start=3):
        asset_cell, _ind, _acr, company_cell, _other, prio, _grp = (list(row) + [None] * 7)[:7]
        if not asset_cell or not company_cell:
            continue
        entry = {
            "row": idx,
            "aliases": _split_multi(asset_cell),
            "companies": _split_multi(company_cell),
            "priority": _norm_priority(prio),
            "moa": "",
        }
        if "undisclosed" in str(asset_cell).lower():
            undisclosed.append(entry)
        else:
            named.append(entry)
    wb.close()
    named, notes = _merge_duplicates(named)
    return named, undisclosed, notes


def _read_g12c(path: Path) -> list[dict]:
    """Hand-authored G12C seed, same pre-expansion shape as the Excel rows."""
    raw = json.loads(path.read_text(encoding="utf-8"))
    out: list[dict] = []
    for rec in raw:
        if rec.get("_not_an_asset") or not rec.get("asset"):
            continue
        out.append({
            "row": None,
            "aliases": _split_multi(rec["asset"]),
            "companies": _split_multi(str(rec.get("company", "")).replace("/", ";")),
            "priority": _norm_priority(rec.get("priority")),
            "moa": rec.get("moa", ""),
            "notes": rec.get("notes", ""),
            "manual": True,
        })
    return out


def build_assets(keywords_path: Path, g12c_path: Path | None, out_path: Path) -> int:
    named, undisclosed, merge_notes = _read_excel_assets(keywords_path)
    manual = _read_g12c(g12c_path) if g12c_path else []
    all_named = named + manual
    if merge_notes:
        print(f"build_kras_assets: merged {len(merge_notes)} duplicate asset row(s) "
              f"in Keywords.xlsx: {'; '.join(merge_notes)}")

    guard = _or_group(GUARD_TERMS)
    records: list[dict] = []

    # Company-guard records are emitted FIRST, before any asset record.
    #
    # The loader assigns `position` in file order and query_builder.feed_queries sweeps in
    # (tab, position) order, so FILE ORDER IS SWEEP ORDER. The sweep is serial and paced,
    # and fetch_feed aborts the whole remaining list after 3 consecutive 429/503 with no
    # resume offset — so whatever sits at the tail is what gets dropped on a bad day.
    # These 182 records are the ONLY monitor the undisclosed-name assets have, so they
    # must not be at the tail. Redundant asset queries are the right thing to lose.
    by_company: dict[str, dict] = {}
    for e in all_named + undisclosed:
        for c in e["companies"]:
            key = re.sub(r"[^a-z0-9]", "", c.lower())      # collapses "Jazz Pharma" variants
            slot = by_company.setdefault(key, {"name": c, "priority": e["priority"],
                                               "rows": []})
            slot["rows"].append(e["row"] if e["row"] else "G12C seed")
            if e["priority"] == "high":
                slot["priority"] = "high"

    for slot in by_company.values():
        c = slot["name"]
        names = _press_names(c)
        rows = ", ".join(str(r) for r in slot["rows"][:6])
        records.append(_record(
            f"{c} (co-only)", " / ".join(names), slot["priority"],
            f"{guard} AND {_or_group(names)}",
            "(" + " OR ".join(f'"{n}"[Affiliation]' for n in names) + f") AND {PUBMED_CLAMP}",
            "",
            notes="Company-level monitor, RAS-guarded. Catches pipeline news naming no "
                  "tracked asset, and is the only possible monitor for an undisclosed asset.",
            source_files=f"Keywords.xlsx KRAS rows: {rows}",
        ))

    # Then one record per named asset — the alias OR-group alone.
    #
    # There is deliberately NO asset+company variant. build_query joins term groups with a
    # SPACE, which Google reads as AND, so `(aliases) ("Company")` is a strict SUBSET of
    # `(aliases)` — it can never return an item the asset-only query misses. On PubMed it
    # is the same string plus an [Affiliation] conjunct, and on routing both carry an
    # identical `asset` list so both fire the same short-circuit. It was 178 queries of
    # pure cost, and it was the margin by which the sweep overran its time limit.
    for e in all_named:
        aliases, companies = e["aliases"], e["companies"]
        if not aliases or not companies:
            continue
        canonical = aliases[0]          # BEFORE expansion — the slug is an md5 of this
        aliases = _expand_code_forms(aliases)
        a_grp = _or_group(aliases)
        prov = "manual — G12C seed" if e.get("manual") else f"Keywords.xlsx KRAS row {e['row']}"

        # A distinctive code or an INN stem is unambiguous on its own; clamping it can only
        # drop a real paper whose abstract happens to omit every clamp term. Keep the clamp
        # only for wide, ordinary-word aliases (Durvalumab, Adebrelimab...) where an
        # unclamped search would crowd genuine KRAS hits out of the date-sorted result cap.
        unambiguous = all(
            any(ch.isdigit() for ch in t) or t.lower().endswith(("rasib", "farnib"))
            for t in aliases
        )
        records.append(_record(
            canonical, " / ".join(companies), e["priority"],
            a_grp,
            a_grp if unambiguous else f"{a_grp} AND {PUBMED_CLAMP}",
            _or_group(aliases),          # OR-group, not "/"-joined: _ct_term passes a
                                         # quoted boolean through verbatim, whereas a slash
                                         # inside an alias would fragment the term.
            moa=e.get("moa", ""), notes=e.get("notes", ""), source_files=prov,
        ))

    # Slug collision self-check. A collision means the loader silently skips a record and
    # the only symptom is an unexplained lower insert count.
    slugs: dict[str, str] = {}
    collisions: list[str] = []
    for r in records:
        s = _slug(r["asset"])
        if s in slugs:
            collisions.append(f"  {s}\n    {slugs[s]!r}\n    {r['asset']!r}")
        slugs[s] = r["asset"]
    if collisions:
        print("build_kras_assets: ABORT — slug collisions:\n" + "\n".join(collisions))
        return 2

    # Guard against re-introducing an unmatchable company token.
    for r in records:
        if not r["asset"].endswith("(co-only)"):
            continue
        for tok in re.findall(r'"([^"]+)"', r["google_string"].split(" AND ", 1)[-1]):
            if "  " in tok:
                print(f"build_kras_assets: ABORT — double space is unmatchable under "
                      f"re.escape: {tok!r}")
                return 2
            if "(" in tok:
                print(f"build_kras_assets: ABORT — spreadsheet annotation leaked into a "
                      f"query: {tok!r}")
                return 2

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(records, indent=2, ensure_ascii=False), encoding="utf-8")

    n_asset, n_co = len(named) + len(manual), len(by_company)
    print(f"build_kras_assets: wrote {len(records)} records -> {out_path}")
    print(f"  company-guard  {n_co:4d}  (emitted FIRST; covers {len(undisclosed)} "
          f"undisclosed-name rows)")
    print(f"  asset-only     {n_asset:4d}  ({len(named)} Excel + {len(manual)} G12C seed)")
    print(f"  => {len(records)} Google monitors + {len(records)} PubMed sources "
          f"= {len(records) * 2} discovery artifacts")
    return 0


# ---------------------------------------------------------------- sources CSV

class _Bookmarks(HTMLParser):
    """Netscape bookmark export -> (url, title, folder-path). Folders nest via <H3>/<DL>."""

    def __init__(self) -> None:
        super().__init__()
        self.stack: list[str] = []
        self.links: list[tuple[str, str, str]] = []
        self._href: str | None = None
        self._text: list[str] = []
        self._in_h3 = False
        self._h3: list[str] = []

    def handle_starttag(self, tag, attrs):
        t = tag.lower()
        if t == "h3":
            self._in_h3, self._h3 = True, []
        elif t == "a":
            self._href = dict(attrs).get("href")
            self._text = []
        elif t == "dl":
            self.stack.append(self._pending if getattr(self, "_pending", None) else "")

    def handle_endtag(self, tag):
        t = tag.lower()
        if t == "h3":
            self._in_h3 = False
            self._pending = "".join(self._h3).strip()
        elif t == "a" and self._href:
            self.links.append((self._href, "".join(self._text).strip(),
                               "/".join(p for p in self.stack if p)))
            self._href = None
        elif t == "dl" and self.stack:
            self.stack.pop()

    def handle_data(self, data):
        if self._in_h3:
            self._h3.append(data)
        elif self._href is not None:
            self._text.append(data)


def _classify(url: str, folder: str) -> str:
    u = url.lower()
    if any(h in u for h in REGULATOR_HINTS):
        return "regulator"
    if any(h in u for h in NEWS_HINTS):
        return "news"
    if any(h in u for h in INVESTOR_HINTS) or "investor" in folder.lower():
        return "investor"
    return "company"


def build_sources(bookmarks_path: Path, out_path: Path) -> int:
    p = _Bookmarks()
    p.feed(bookmarks_path.read_text(encoding="utf-8", errors="replace"))

    rows: list[dict] = []
    seen: set[str] = set()
    skipped = {"query": 0, "ctis": 0, "social": 0, "dupe": 0, "bad": 0}
    ctis_urls: list[str] = []

    for url, title, folder in p.links:
        if not url.lower().startswith("http"):
            skipped["bad"] += 1
            continue
        host = (urlparse(url).netloc or "").lower()
        bare = host[4:] if host.startswith("www.") else host
        if bare in SOCIAL_HOSTS or host in SOCIAL_HOSTS:
            skipped["social"] += 1
            continue
        if host in CTIS_HOSTS or bare in CTIS_HOSTS:
            skipped["ctis"] += 1
            ctis_urls.append(url)
            continue
        if host in QUERY_HOSTS or bare in QUERY_HOSTS or "/search?" in url.lower():
            skipped["query"] += 1
            continue
        norm = url.rstrip("/").lower()
        if norm in seen:
            skipped["dupe"] += 1
            continue
        seen.add(norm)
        rows.append({
            "url": url,
            "name": (title or host)[:255],
            "feed_key": FEED_KEY,
            "source_type": _classify(url, folder),
            "trust_score": 7,
            "crawl_batch_group": "kras_monitor",
            "recency_hours": 72,
        })

    out_path.parent.mkdir(parents=True, exist_ok=True)
    with out_path.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=["url", "name", "feed_key", "source_type",
                                           "trust_score", "crawl_batch_group", "recency_hours"])
        w.writeheader()
        w.writerows(rows)

    by_type: dict[str, int] = {}
    for r in rows:
        by_type[r["source_type"]] = by_type.get(r["source_type"], 0) + 1
    print(f"build_kras_assets: wrote {len(rows)} sources -> {out_path}")
    print(f"  by type: {by_type}")
    print(f"  skipped: {skipped}")
    if ctis_urls:
        print(f"  NOTE {len(ctis_urls)} EU CTIS trial pages are not loadable — the CTIS "
              f"connector is search-only, with no fetch-by-ctNumber path. Left out "
              f"deliberately rather than loaded as dead sources.")
    return 0


# ---------------------------------------------------------------- NCT watchlist

def build_watchlist(keywords_path: Path, out_path: Path) -> int:
    import openpyxl

    wb = openpyxl.load_workbook(keywords_path, read_only=True, data_only=True)
    ncts: list[str] = []
    seen: set[str] = set()

    def _add(text) -> None:
        for m in re.findall(r"NCT\d{8}", str(text or "").upper()):
            if m not in seen:
                seen.add(m)
                ncts.append(m)

    for row in wb["KRAS NCT ID"].iter_rows(min_row=2, values_only=True):
        _add(row[0] if row else None)
    for row in wb["KRAS"].iter_rows(min_row=3, values_only=True):
        _add(row[2] if len(row) > 2 else None)   # TRIAL ACRONYM column holds trial IDs
    wb.close()

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(
        "# KRAS curated trial watchlist — one NCT id per line.\n"
        "# Union of Keywords.xlsx 'KRAS NCT ID' sheet and the ids embedded in the\n"
        "# 'KRAS' sheet's TRIAL ACRONYM column. Consumed by backfill_kras_nct_watchlist.py.\n"
        + "\n".join(ncts) + "\n",
        encoding="utf-8",
    )
    print(f"build_kras_assets: wrote {len(ncts)} NCT ids -> {out_path}")
    return 0


# ---------------------------------------------------------------- cli

def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--keywords", type=Path, help="path to Keywords.xlsx")
    ap.add_argument("--g12c", type=Path, default=None, help="hand-authored G12C seed json")
    ap.add_argument("--bookmarks", type=Path, help="path to the Netscape bookmarks export")
    ap.add_argument("--out", type=Path, help="output path (assets.json or sources csv)")
    ap.add_argument("--nct-watchlist", type=Path, default=None,
                    help="write the NCT watchlist here (needs --keywords)")
    args = ap.parse_args()

    if args.nct_watchlist:
        if not args.keywords:
            ap.error("--nct-watchlist needs --keywords")
        return build_watchlist(args.keywords, args.nct_watchlist)
    if args.bookmarks:
        if not args.out:
            ap.error("--bookmarks needs --out")
        return build_sources(args.bookmarks, args.out)
    if args.keywords:
        if not args.out:
            ap.error("--keywords needs --out")
        return build_assets(args.keywords, args.g12c, args.out)
    ap.error("one of --keywords / --bookmarks / --nct-watchlist is required")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())

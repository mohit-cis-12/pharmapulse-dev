# INIT-CHAIN: no - a developer-machine transform, not a container step. It reads the
# client handover files from a local path that exists only on the analyst laptop, and
# writes the reviewable pack into scripts/remix_config/. The loaders in that pack's
# README are the container-side steps; this is what produces their input.
"""Convert the Remix Therapeutics handover into the loadable ``remix_config/`` pack.

Three client files in, five kinds of artifact out:

    AML & ACC Keyowrds-Final (1).xlsx   ->  {aml,acc,myb}_assets.json
                                            {aml,acc,myb}_keyword_terms.txt
                                            remix_trial_acronyms.csv
                                            remix_nct_watchlist.txt
    bookmarks_8_7_26.html               ->  remix_sources.csv
    Google_Alerts_Search_Strings.xlsx   ->  (cross-check only, see --audit-alerts)

Modelled on ``build_kras_assets.py`` and it keeps that script's hard-won invariants —
company-guard records first (file order is sweep order), the slug-collision self-check,
the unmatchable-company ABORT guard, ``_expand_code_forms``. What differs is documented
inline; the differences are real, not cosmetic.

THREE FEEDS, NOT A FAMILY. ``AML`` and ``ACC`` are unrelated diseases that share exactly
one asset (REM-422, the client's own). ``MYB`` is the target class Remix competes in: 9 of
its 11 assets appear on no other sheet. There is no parent key and no broadcast gate — the
union-scan in ``materiality.content_indications`` already routes an article to every feed
whose vocabulary it matches, which is all three flat feeds need.

    python scripts/build_remix_assets.py --keywords "C:/Dikshant/remix/AML & ACC Keyowrds-Final (1).xlsx" --outdir scripts/remix_config
    python scripts/build_remix_assets.py --bookmarks "C:/Dikshant/remix/bookmarks_8_7_26.html" --outdir scripts/remix_config
    python scripts/build_remix_assets.py --keywords "..." --alerts "C:/Dikshant/remix/Google_Alerts_Search_Strings.xlsx" --audit-alerts
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
import sys
import unicodedata
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlparse

# ---------------------------------------------------------------- feed topology

# sheet name -> (feed_key, label, pubmed MeSH clamp)
#
# THE 3-CHARACTER TRAP, and why it shapes everything below. Two independent filters drop
# short tokens:
#   * load_keyword_rules_from_assets._is_asset_like — a term needs a digit, a hyphen, or
#     >= 6 chars, else it is deleted from the compiled query. Silently.
#   * materiality.content_indications (:193) — only keyword_terms of len >= 4 are matched.
# "AML", "ACC" and "MYB" are all 3 chars with no digit and no hyphen, so all three feed
# names fail BOTH. KRAS escaped this by being exactly 4 characters; Remix does not.
#
# Consequence, stated plainly because it is a real coverage limit and not a bug we can
# code around: an article whose ONLY disease token is the bare acronym will not
# content-route. In practice the body almost always spells the disease out at least once
# and the scan reads title+body, so inclusion mostly survives; what degrades is the
# `subject` flag, which is title-only. Assets still route via their own keyword_rule.
SHEETS: dict[str, dict] = {
    "AML Monitoring": {
        "feed_key": "AML",
        "label": "Acute Myeloid Leukemia",
        "mesh": '"Leukemia, Myeloid, Acute"[MeSH Terms]',
        "batch": "remix_monitor",
    },
    "ACC": {
        "feed_key": "ACC",
        "label": "Adenoid Cystic Carcinoma",
        "mesh": '"Carcinoma, Adenoid Cystic"[MeSH Terms]',
        "batch": "remix_monitor",
    },
    "MYB": {
        "feed_key": "MYB",
        "label": "MYB (target class)",
        "mesh": '"Proto-Oncogene Proteins c-myb"[MeSH Terms]',
        "batch": "remix_monitor",
    },
}

# Column order in the remix workbook. NOTE this differs from the KRAS sheet, where
# PRIORITY sat at index 5 — copying that index here would read every priority as blank
# and silently band all 230 assets to "medium".
COL_ASSET, COL_INDICATION, COL_TRIAL, COL_COMPANY, COL_PRIORITY = 0, 1, 2, 3, 4

# ---------------------------------------------------------------- bookmark routing

# The client already partitioned their bookmarks by programme, so feed_key comes from
# their own folder tree rather than a guess. Checked longest-first: "Social Media ACC"
# must not be read as the "ACC" branch.
FOLDER_FEED: tuple[tuple[str, str], ...] = (
    ("aml: high priority", "AML"),
    ("social media acc", "ACC"),
    ("social media myb", "MYB"),
    ("patents - acc", "ACC"),
    ("myb patents", "MYB"),
    ("clinical trial.gov (acc)", "ACC"),
    ("/aml", "AML"),
    ("/acc", "ACC"),
    ("/myb", "MYB"),
)

SOCIAL_HOSTS = {"x.com", "twitter.com", "linkedin.com", "youtube.com", "facebook.com",
                "vimeo.com", "ispot.tv", "instagram.com", "t.co"}
QUERY_HOSTS = {"google.com", "www.google.com", "news.google.com", "pubmed.ncbi.nlm.nih.gov",
               "clinicaltrials.gov", "classic.clinicaltrials.gov", "www.clinicaltrials.gov"}
CTIS_HOSTS = {"euclinicaltrials.eu", "www.euclinicaltrials.eu"}

# NEW vs the KRAS converter, which never met one: patent databases.
#
# There is no patent connector anywhere in pharma_ci/crawler/ (clinicaltrials, openfda,
# pubmed, sec_edgar and nothing else), and SourceType.patent is declared but referenced by
# no code path. Loaded as ordinary company sources these 9 URLs would be crawled forever
# and never yield an article — and two of them carry a `requestToken` JWT that is already
# expired, so they are dead even in a browser. Skipped and REPORTED with their document
# numbers, exactly as build_kras_assets handles EU CTIS: a category the client explicitly
# curated must not be erased silently.
PATENT_HOSTS = {"patentscope.wipo.int", "ppubs.uspto.gov", "patents.google.com",
                "worldwide.espacenet.com", "www.lens.org", "lens.org", "www.wipo.int",
                "wipo.int", "patft.uspto.gov", "appft.uspto.gov"}
_PATENT_DOC_RE = re.compile(r"\b((?:WO|EP|US|CN|JP|KR)\s?\d{6,13}(?:[A-Z]\d?)?)\b", re.I)

# Bookmarked junk that is not a source: an auth-walled tenant doc, the client's own admin
# panel, a typo'd host whose correct spelling is ALSO bookmarked.
JUNK_HOSTS = {"innoreader.com", "remix.eazeeview.com"}
JUNK_PATH = ("sharepoint.com", "/admin_panel", "/login", "accounts.google.com")

INVESTOR_HINTS = ("investor", "investors", "/ir/", "ir.", "sec.gov", "q4cdn", "shareholder")
REGULATOR_HINTS = ("fda.gov", "ema.europa.eu", "nmpa.gov.cn", "gov.uk", "pmda.go.jp",
                   "canada.ca", "tga.gov.au", "ec.europa.eu", "nccn.org", "mfds.go.kr")
NEWS_HINTS = ("fiercebiotech", "fiercepharma", "endpts", "biopharmadive", "statnews",
              "reuters", "globenewswire", "prnewswire", "businesswire", "streetinsider",
              "pharmaphorum", "oncologypipeline", "onclive", "healio", "ashpublications",
              "medscape", "targetedonc", "cancernetwork")

# ---------------------------------------------------------------- data repairs
#
# Every entry below is a defect found by reading the client's actual cells. They are fixed
# HERE, at build time, rather than by editing the client's workbook — the workbook is the
# hand-off of record and must stay byte-identical to what they sent, so the repairs live in
# code where they are reviewable and reversible.

# A missing semicolon fused two aliases into one unmatchable token.
#
# Keys are written naturally and normalised at import (see below), because the lookup runs
# on _norm(), which strips hyphens: a hand-written "lp-118lp118" key can never match the
# "lp118lp118" the lookup actually produces. "rvu120romaciclib" happened to work only
# because it contains no hyphen — precisely the kind of near-miss that hides.
_ALIAS_SPLITS_RAW: dict[str, list[str]] = {
    "RVU120Romaciclib": ["RVU120", "Romaciclib"],   # ACC row 10
    "LP-118LP118": ["LP-118", "LP118"],             # AML row 67
}

# Alias codes that are typos of a canonical form which is ALREADY in the same OR-group, so
# dropping them costs zero recall and removes a term that can only mis-hit.
_BOGUS_ALIASES = {"shr-1921", "immu0132", "sls-0009", "e-708", "e708"}

# Row-2 vocabulary terms that must NOT become content-routing terms.
#
# "AdCC" is the client's shorthand for adenoid cystic carcinoma, but matching is
# case-insensitive and ADCC is antibody-dependent cellular cytotoxicity — one of the most
# common acronyms in oncology and antibody literature. As a routing term it would tag a
# large share of all ADC/antibody coverage as adenoid cystic carcinoma. The disease has 16
# other synonyms in the same cell, every one of them unambiguous, so dropping this costs
# nothing real. (It also fails the loader's asset filter, so it was already absent from
# the query side — this closes the routing side too.)
_DROP_ROUTING_TERMS = {"adcc"}

# Terms that would match far beyond the asset they belong to. IL-3 is the load-bearing one:
# IL-3R-alpha IS CD123, and the AML sheet carries ~8 separate CD123-directed assets, so a
# bare "IL-3" match term mis-attributes every one of them to a single row.
_DROP_ALIASES = {"il-3", "il 3", "il3", "5 ac", "ex02", "xs04", "adcc"}

# Sponsor spellings that cannot match a real press release. Confirmed against the client's
# own bookmarks (Cellestia) and standard usage (Janssen). Flagged to the client for
# confirmation, but corrected here so the monitors work in the meantime.
_PRESS_ALIASES: dict[str, list[str]] = {
    "jansen": ["Janssen", "Johnson & Johnson"],
    "cellesta biotech": ["Cellestia Biotech", "Cellestia Biotech AG"],
    "remix therapeutics": ["Remix Therapeutics", "RMTX"],
    # "Merck" alone is two different companies: Merck & Co. (US, trades as MSD outside
    # North America) and Merck KGaA (Darmstadt). The AML sheet means the former.
    "merck & co.": ["Merck & Co", "MSD", "Merck Sharp & Dohme"],
    "institute for biochemistry, westfalische-wilhelms-universitat": ["University of Munster"],
    "westfalische wilhelms-universitat": ["University of Munster"],
    "university of munster": ["University of Munster"],
    "ucl great ormond street institute of child health": ["UCL Great Ormond Street"],
    "molecular pharmacology program": ["Memorial Sloan Kettering"],
}

# Values sitting in the NCT/ACRONYM column that are not trials at all.
_NOT_A_TRIAL = {"base therapeutics", "ina03", "hovon", "precog", "swog", "alliance",
                "eortc", "gimema", "ecog-acrin"}

# Trial acronyms that are ordinary English words. app.keyword_rules.feeds_for_text scans
# system-wide with no per-source scoping, so a bare "ACHIEVE" tags any article containing
# that word. Kept ONLY in compound form (the loader reads acronym + aliases identically).
_GENERIC_ACRONYMS = {"achieve", "alive", "elevate", "imagine", "impress", "agile", "save",
                     "rapid", "artemis", "frida", "eviction", "culminate", "advance",
                     "ascertain", "augment", "antares", "aria", "embl", "emblem"}


def _ascii_fold(s: str) -> str:
    """NFKD-fold accents and map the Greek letters a drug alias actually uses.

    AML row 48 is ``CAR-<gamma><delta>T cells``. Matching is Unicode-aware so the stored
    form works as written, but every ASCII rendering a publisher might print
    ("CAR-gamma-delta T cells", "gd CAR-T") misses. Emitting the folded siblings costs one
    OR-term each and no extra query."""
    out = s
    for greek, latin in (("\u03b3", "gamma"), ("\u03b4", "delta"), ("\u03b1", "alpha"),
                         ("\u03b2", "beta"), ("\u03ba", "kappa"), ("\u03bc", "mu")):
        out = out.replace(greek, latin)
    return unicodedata.normalize("NFKD", out).encode("ascii", "ignore").decode()


# ---------------------------------------------------------------- shared helpers

def _slug(text: str, prefix: str = "asset") -> str:
    """Mirror of load_keyword_rules_from_assets._slugify — for the collision self-check."""
    base = re.sub(r"[^a-z0-9]+", "-", (text or "").lower()).strip("-")[:40] or "x"
    return f"{prefix}-{base}-{hashlib.md5((text or '').encode('utf-8')).hexdigest()[:6]}"


def _straighten(s: str) -> str:
    return (s or "").replace("\u201c", '"').replace("\u201d", '"').replace("\u2019", "'")


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", _ascii_fold(str(s or "")).lower())


# Normalised once, at import, through the SAME function the lookup uses — so a key can
# never silently fail to match the form it is compared against.
_ALIAS_SPLITS: dict[str, list[str]] = {_norm(k): v for k, v in _ALIAS_SPLITS_RAW.items()}


def _split_multi(cell) -> list[str]:
    """Semicolon cell -> clean list, order preserved, case-insensitively deduped,
    with the known fused-alias repairs applied."""
    seen: set[str] = set()
    out: list[str] = []
    for part in str(cell or "").split(";"):
        p = _straighten(part).strip()
        if not p:
            continue
        for piece in _ALIAS_SPLITS.get(_norm(p), [p]):
            if piece.lower() not in seen:
                seen.add(piece.lower())
                out.append(piece)
    return out


def _is_asset_like(term: str) -> bool:
    """Local copy of the loader's filter, so the converter can WARN about a term the
    loader would silently delete rather than emitting it and hoping."""
    tl = term.strip().lower()
    if not tl:
        return False
    return any(c.isdigit() for c in tl) or "-" in tl or len(tl) >= 6


def _or_group(terms: list[str]) -> str:
    return "(" + " OR ".join(f'"{t}"' for t in terms) + ")" if terms else ""


_CODE_RE = re.compile(r"^([A-Za-z]{2,8})[\s\-]?(\d{2,7}[A-Za-z]?)$")


def _expand_code_forms(aliases: list[str]) -> list[str]:
    """Add hyphen / space / concatenated siblings of any code-like alias, plus an ASCII
    fold of anything carrying a non-ASCII character."""
    out = list(aliases)
    have = {a.lower() for a in out}

    def _push(v: str) -> None:
        if v and v.lower() not in have:
            have.add(v.lower())
            out.append(v)

    for a in aliases:
        m = _CODE_RE.match(a.strip())
        if m:
            stem, num = m.group(1), m.group(2)
            for v in (f"{stem}{num}", f"{stem}-{num}", f"{stem} {num}"):
                _push(v)
        if any(ord(ch) > 127 for ch in a):
            folded = _ascii_fold(a).strip()
            _push(folded)
            _push(re.sub(r"\s+", " ", folded.replace("-", " ")).strip())
    return out


# Legal suffixes, stripped so the SHORT press form is emitted alongside the registered
# name. The word boundary goes BEFORE the alternation and the trailing period is optional
# AFTER it — the KRAS version wrote `Co\.\b`, which can never match a "Co." that ends the
# string (a period is not a word character, so there is no boundary to its right). That
# silently leaked 7 unmatchable company tokens out of the remix sheet: "Merck & Co.",
# "Byondis B.V.", "Qilu Pharmaceutical Co." and four more. The ABORT guard below caught
# them, which is exactly what it is for.
#
# `\s+` (not `\s*`) before the suffix keeps a company whose name STARTS with one of these
# tokens intact — stripping from position 0 would erase the whole name.
_LEGAL = re.compile(
    r"\s*[,(]?\s+\b(?:Co|Corp|Inc|Ltd|LLC|L\.L\.C|GmbH|A/S|Pte|Pty|S\.A|S\.p\.A|AB|AG|"
    r"N\.V|B\.V|PLC|plc|KGaA|SAS|Oy|AS)\b\.?.*$",
    re.I,
)
_PAREN = re.compile(r"\s*\([^)]*\)")


def _press_names(company: str) -> list[str]:
    c = re.sub(r"\s+", " ", _straighten(company)).strip()
    out = [c]
    for extra in _PRESS_ALIASES.get(_ascii_fold(c).lower(), []):
        out.append(extra)
    # Strip trailing conjunctions/punctuation too: "Merck & Co." reduces to "Merck &",
    # and a dangling ampersand is re.escape'd into a term no headline can match.
    short = _LEGAL.sub("", _PAREN.sub("", c)).strip(" ,-&/+.")
    if short and short.lower() != c.lower():
        out.append(short)
    if any(ord(ch) > 127 for ch in c):
        out.append(_ascii_fold(c).strip())
    seen: set[str] = set()
    cand: list[str] = []
    for t in out:
        t = re.sub(r"\s+", " ", t).strip()
        if t and t.lower() not in seen:
            seen.add(t.lower())
            cand.append(t)
    matchable = [t for t in cand if "(" not in t and not t.rstrip().endswith(".")]
    return matchable or cand[:1]


def _norm_priority(v) -> str:
    p = str(v or "").strip().lower()
    return p if p in ("high", "medium", "low") else "medium"


def _record(asset: str, company: str, priority: str, google: str, pubmed: str,
            ct: str, moa: str = "", notes: str = "", source_files: str = "") -> dict:
    return {
        "asset": asset, "company": company, "priority": priority,
        "google_string": google, "pubmed_string": pubmed, "ct_keyword_string": ct,
        "biomarker": "", "esrm": "", "phase": "", "moa": moa, "modality": "",
        "indication": "", "src1": "", "src2": "", "src3": "", "src4": "", "src5": "",
        "source_files": source_files, "notes": notes,
    }


_PRIORITY_RANK = {"high": 3, "medium": 2, "low": 1}


def _merge_duplicates(rows: list[dict]) -> tuple[list[dict], list[str]]:
    """Collapse rows describing the same drug.

    WIDER than the KRAS version, which keyed on the FIRST alias only and therefore left
    real same-drug pairs unmerged whenever the client listed them under different lead
    names — ACC r26 "AL-3818" vs r28 "Anlotinib" (same company, same NCT06145308), and
    AML r4 "ASTX727" vs r14 "INQOVI" (same molecule, Astex/Otsuka). Keying on ANY shared
    alias catches those. Union the aliases and companies, keep the strongest priority, so
    a merge can only ever add terms."""
    merged: list[dict] = []
    index: dict[str, int] = {}
    notes: list[str] = []
    for e in rows:
        keys = {_norm(a) for a in e["aliases"] if _norm(a)}
        hit = next((index[k] for k in keys if k in index), None)
        if hit is None:
            pos = len(merged)
            merged.append(e)
            for k in keys:
                index[k] = pos
            continue
        prev = merged[hit]
        notes.append(f"{e['aliases'][0]} into {prev['aliases'][0]} "
                     f"(rows {prev['row']} + {e['row']})")
        for a in e["aliases"]:
            if a.lower() not in {x.lower() for x in prev["aliases"]}:
                prev["aliases"].append(a)
        for c in e["companies"]:
            if c.lower() not in {x.lower() for x in prev["companies"]}:
                prev["companies"].append(c)
        if _PRIORITY_RANK.get(e["priority"], 0) > _PRIORITY_RANK.get(prev["priority"], 0):
            prev["priority"] = e["priority"]
        for k in keys:
            index.setdefault(k, hit)
    return merged, notes


# ---------------------------------------------------------------- workbook read

def _read_sheet(wb, sheet: str) -> tuple[list[str], list[dict], list[str]]:
    """(vocabulary, assets, merge_notes) for one sheet.

    Row 1 is the header; row 2 carries the indication/target vocabulary in the INDICATION
    column and is NOT an asset; assets start at row 3."""
    ws = wb[sheet]
    rows = list(ws.iter_rows(values_only=True))
    vocab = _split_multi(rows[1][COL_INDICATION]) if len(rows) > 1 else []

    assets: list[dict] = []
    for idx, row in enumerate(rows[2:], start=3):
        cells = (list(row) + [None] * 5)[:5]
        asset_cell, _ind, trial_cell, company_cell, prio = cells
        if not asset_cell or not str(asset_cell).strip():
            continue
        aliases = [a for a in _split_multi(asset_cell)
                   if _norm(a) not in {_norm(x) for x in _BOGUS_ALIASES}
                   and a.strip().lower() not in _DROP_ALIASES]
        if not aliases:
            continue
        assets.append({
            "row": idx,
            "aliases": aliases,
            "companies": _split_multi(company_cell),
            "priority": _norm_priority(prio),
            "trials": str(trial_cell or ""),
        })
    assets, notes = _merge_duplicates(assets)
    return vocab, assets, notes


# ---------------------------------------------------------------- assets.json

def build_assets(keywords_path: Path, outdir: Path) -> int:
    import openpyxl

    wb = openpyxl.load_workbook(keywords_path, read_only=True, data_only=True)
    missing = [s for s in SHEETS if s not in wb.sheetnames]
    if missing:
        print(f"build_remix_assets: ABORT — workbook has no sheet(s) {missing}; "
              f"found {wb.sheetnames}")
        return 2

    outdir.mkdir(parents=True, exist_ok=True)
    grand = 0
    for sheet, cfg in SHEETS.items():
        feed = cfg["feed_key"]
        vocab, assets, merge_notes = _read_sheet(wb, sheet)

        # Guard vocabulary: the client's own row-2 terms, minus any the loader's
        # _is_asset_like would delete. Reported, never silently dropped.
        guard_terms = [t for t in vocab if _is_asset_like(t)]
        rejected = [t for t in vocab if not _is_asset_like(t)]
        clamp = f"({' OR '.join(f'{chr(34)}{t}{chr(34)}' for t in guard_terms)} OR {cfg['mesh']})"
        guard = _or_group(guard_terms)

        records: list[dict] = []

        # Company-guard records FIRST. File order is sweep order (the loader assigns
        # `position` in file order and query_builder.feed_queries sweeps in that order),
        # and fetch_feed abandons the tail of a sweep after 3 consecutive 429/503 with no
        # resume offset. Company monitors are the only way to catch a financing or
        # licensing story that names no tracked molecule — which is precisely the gap in
        # the client's own Google Alerts — so they must never sit at the tail.
        # ONE monitor per company CELL, not per semicolon-separated token.
        #
        # The client writes the company column as "Astex Pharmaceuticals;ASTX;Taiho
        # Oncology;Otsuka Holdings" — the name, its ticker, and any partners. Treating each
        # token as its own company (which is what the KRAS converter did, because the KRAS
        # sheet carried no tickers) produced BOTH "Astex Pharmaceuticals (co-only)" AND
        # "ASTX (co-only)": two monitors for one company, and 49 of AML's 212 were bare
        # stock tickers standing alone. Grouping by the cell's FIRST token and folding the
        # rest in as aliases removes the duplicate queries and keeps the ticker as a
        # legitimate OR-alternative — press releases really do print "(NASDAQ: RMTX)".
        #
        # Short tokens are safe HERE in a way they would not be alone: the emitted query is
        # `(disease vocabulary) AND (company group)`, so even a 3-letter ticker can only
        # match inside an article that already satisfies the AML/ACC/MYB guard. Only
        # <=2-char tokens are dropped, being too weak to carry meaning at any width.
        by_company: dict[str, dict] = {}
        for e in assets:
            cells = [c for c in e["companies"] if len(c.strip()) > 2]
            if not cells:
                continue
            canonical = cells[0]
            slot = by_company.setdefault(_norm(canonical), {
                "name": canonical, "aliases": [], "priority": e["priority"], "rows": []})
            for c in cells:
                if c.lower() not in {x.lower() for x in slot["aliases"]}:
                    slot["aliases"].append(c)
            slot["rows"].append(e["row"])
            if e["priority"] == "high":
                slot["priority"] = "high"

        for slot in by_company.values():
            names: list[str] = []
            for alias in slot["aliases"]:
                for n in _press_names(alias):
                    if n.lower() not in {x.lower() for x in names}:
                        names.append(n)
            rows = ", ".join(str(r) for r in slot["rows"][:6])
            records.append(_record(
                f"{slot['name']} (co-only)", " / ".join(names), slot["priority"],
                f"{guard} AND {_or_group(names)}",
                "(" + " OR ".join(f'"{n}"[Affiliation]' for n in names) + f") AND {clamp}",
                "",
                notes=f"Company-level monitor, {feed}-guarded. Catches pipeline, financing "
                      f"and licensing news naming no tracked asset.",
                source_files=f"{sheet} rows: {rows}",
            ))

        # Then one record per asset. No asset+company variant: build_query joins groups
        # with a space, which Google reads as AND, so (aliases) AND (company) is a strict
        # SUBSET of (aliases) and can never return anything the asset-only query misses.
        for e in assets:
            aliases, companies = e["aliases"], e["companies"]
            if not aliases or not companies:
                continue
            canonical = aliases[0]           # BEFORE expansion — the slug is md5 of this
            expanded = _expand_code_forms(aliases)
            kept = [t for t in expanded if _is_asset_like(t)]
            lost = [t for t in expanded if not _is_asset_like(t)]
            if not kept:
                print(f"  ! {feed} row {e['row']}: every alias of {canonical!r} fails the "
                      f"loader's asset filter — this asset would be invisible; skipped")
                continue
            a_grp = _or_group(kept)
            unambiguous = all(
                any(ch.isdigit() for ch in t) or t.lower().endswith(("rasib", "tinib", "mab"))
                for t in kept
            )
            records.append(_record(
                canonical, " / ".join(companies), e["priority"],
                a_grp,
                a_grp if unambiguous else f"{a_grp} AND {clamp}",
                _or_group(kept),
                notes=("dropped by the loader's asset filter: " + ", ".join(lost)) if lost else "",
                source_files=f"{sheet} row {e['row']}",
            ))

        # Slug collisions make the loader skip a record; the only symptom is a lower
        # insert count, so catch it here instead.
        slugs: dict[str, str] = {}
        collisions: list[str] = []
        for r in records:
            s = _slug(r["asset"])
            if s in slugs:
                collisions.append(f"  {s}\n    {slugs[s]!r}\n    {r['asset']!r}")
            slugs[s] = r["asset"]
        if collisions:
            print(f"build_remix_assets: ABORT — slug collisions in {feed}:\n" + "\n".join(collisions))
            return 2

        for r in records:
            if not r["asset"].endswith("(co-only)"):
                continue
            for tok in re.findall(r'"([^"]+)"', r["google_string"].split(" AND ", 1)[-1]):
                if "  " in tok:
                    print(f"build_remix_assets: ABORT — double space is unmatchable under "
                          f"re.escape: {tok!r}")
                    return 2
                if "(" in tok:
                    print(f"build_remix_assets: ABORT — annotation leaked into a query: {tok!r}")
                    return 2

        out = outdir / f"{feed.lower()}_assets.json"
        out.write_text(json.dumps(records, indent=2, ensure_ascii=False), encoding="utf-8")

        terms_out = outdir / f"{feed.lower()}_keyword_terms.txt"
        routable = [t for t in vocab
                    if len(t) >= 4 and t.strip().lower() not in _DROP_ROUTING_TERMS]
        too_short = [t for t in vocab if len(t) < 4]
        ambiguous = [t for t in vocab if t.strip().lower() in _DROP_ROUTING_TERMS]
        header = [f"# {feed} — content-routing vocabulary ({cfg['label']}).",
                  f"# Verbatim from the client's '{sheet}' sheet, row 2, except as noted."]
        if too_short:
            header.append(
                f"# OMITTED as unroutable: {', '.join(too_short)} — "
                f"materiality.content_indications matches only terms of >= 4 chars, so "
                f"emitting these would add a term the scan silently drops.")
        if ambiguous:
            header.append(
                f"# OMITTED as ambiguous: {', '.join(ambiguous)} — see _DROP_ROUTING_TERMS "
                f"in build_remix_assets.py for why.")
        terms_out.write_text("\n".join(header) + "\n"
                             + "\n".join(t.lower() for t in routable) + "\n",
                             encoding="utf-8")
        unroutable = too_short + ambiguous

        n_co = len(by_company)
        print(f"build_remix_assets: {feed:4s} -> {len(records):4d} records "
              f"({n_co} company-guard + {len(records) - n_co} asset) -> {out.name}")
        print(f"                    {len(routable):4d} routing terms -> {terms_out.name}"
              + (f"   [unroutable: {unroutable}]" if unroutable else ""))
        if rejected:
            print(f"                    guard vocabulary dropped by the asset filter: {rejected}")
        if merge_notes:
            print(f"                    merged {len(merge_notes)} duplicate row(s): "
                  f"{'; '.join(merge_notes)}")
        grand += len(records)

    wb.close()
    print(f"build_remix_assets: {grand} records total across {len(SHEETS)} feeds "
          f"=> {grand} Google monitors + {grand} PubMed sources")
    return 0


# ---------------------------------------------------------------- sources CSV

class _Bookmarks(HTMLParser):
    """Netscape bookmark export -> (url, title, folder-path)."""

    def __init__(self) -> None:
        super().__init__()
        self.stack: list[str] = []
        self.links: list[tuple[str, str, str]] = []
        self._href: str | None = None
        self._text: list[str] = []
        self._in_h3 = False
        self._h3: list[str] = []
        self._pending = ""

    def handle_starttag(self, tag, attrs):
        t = tag.lower()
        if t == "h3":
            self._in_h3, self._h3 = True, []
        elif t == "a":
            self._href = dict(attrs).get("href")
            self._text = []
        elif t == "dl":
            self.stack.append(self._pending or "")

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


def _feed_for_folder(folder: str) -> str | None:
    f = "/" + folder.lower()
    for needle, feed in FOLDER_FEED:
        if needle in f:
            return feed
    return None


def _classify(url: str, folder: str) -> str:
    u = url.lower()
    if any(h in u for h in REGULATOR_HINTS):
        return "regulator"
    if any(h in u for h in NEWS_HINTS):
        return "news"
    if any(h in u for h in INVESTOR_HINTS) or "investor" in folder.lower():
        return "investor"
    return "company"


def _canon_url(url: str) -> str:
    """Dedup key. Host+path only: the export carries the same page several times with
    differing _gl / _ga / utm_ tracking params, which a raw-string compare treats as
    distinct (the KRAS pack shipped one page twice for exactly that reason)."""
    p = urlparse(url)
    host = (p.netloc or "").lower()
    host = host[4:] if host.startswith("www.") else host
    return f"{host}{(p.path or '/').rstrip('/').lower()}"


def build_sources(bookmarks_path: Path, outdir: Path) -> int:
    p = _Bookmarks()
    p.feed(bookmarks_path.read_text(encoding="utf-8", errors="replace"))

    rows: list[dict] = []
    seen: set[str] = set()
    skipped = {"query": 0, "ctis": 0, "social": 0, "patent": 0, "junk": 0,
               "dupe": 0, "bad": 0, "unrouted": 0}
    patent_docs: list[str] = []

    for url, title, folder in p.links:
        low = url.lower()
        if not low.startswith("http"):
            skipped["bad"] += 1
            continue
        host = (urlparse(url).netloc or "").lower()
        bare = host[4:] if host.startswith("www.") else host
        if bare in SOCIAL_HOSTS or host in SOCIAL_HOSTS:
            skipped["social"] += 1
            continue
        if bare in PATENT_HOSTS or host in PATENT_HOSTS:
            skipped["patent"] += 1
            m = _PATENT_DOC_RE.search(url) or _PATENT_DOC_RE.search(title or "")
            patent_docs.append(m.group(1).upper().replace(" ", "") if m else url[:70])
            continue
        if host in CTIS_HOSTS or bare in CTIS_HOSTS:
            skipped["ctis"] += 1
            continue
        if host in QUERY_HOSTS or bare in QUERY_HOSTS or "/search?" in low:
            skipped["query"] += 1
            continue
        if bare in JUNK_HOSTS or any(j in low for j in JUNK_PATH):
            skipped["junk"] += 1
            continue
        feed = _feed_for_folder(folder)
        if feed is None:
            # Root-level and "To check" bookmarks the client never filed under a
            # programme. Reported, not guessed at — a wrong feed_key is worse than none.
            skipped["unrouted"] += 1
            continue
        key = _canon_url(url)
        if key in seen:
            skipped["dupe"] += 1
            continue
        seen.add(key)
        rows.append({
            "url": url,
            "name": (title or host)[:255],
            "feed_key": feed,
            "source_type": _classify(url, folder),
            "trust_score": 7,
            "crawl_batch_group": "remix_monitor",
            "recency_hours": 72,
        })

    outdir.mkdir(parents=True, exist_ok=True)
    out = outdir / "remix_sources.csv"
    with out.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=["url", "name", "feed_key", "source_type",
                                           "trust_score", "crawl_batch_group", "recency_hours"])
        w.writeheader()
        w.writerows(rows)

    by_feed: dict[str, int] = {}
    by_type: dict[str, int] = {}
    for r in rows:
        by_feed[r["feed_key"]] = by_feed.get(r["feed_key"], 0) + 1
        by_type[r["source_type"]] = by_type.get(r["source_type"], 0) + 1
    print(f"build_remix_assets: wrote {len(rows)} sources -> {out}")
    print(f"  by feed: {by_feed}")
    print(f"  by type: {by_type}")
    print(f"  skipped: {skipped}")
    if patent_docs:
        print(f"  NOTE {len(patent_docs)} patent links are NOT loadable — there is no patent "
              f"connector in pharma_ci/crawler/, and 2 of these carry expired session "
              f"tokens. Left out deliberately rather than loaded as sources that can never "
              f"yield an article. Document numbers, for a manual watchlist:")
        print(f"       {', '.join(sorted(set(patent_docs)))}")
    if skipped["unrouted"]:
        print(f"  NOTE {skipped['unrouted']} bookmarks sit outside the AML/ACC/MYB folders "
              f"(root level and 'To check'). Not routed rather than guessed at — rerun "
              f"after the client files them, or assign by hand.")
    return 0


# ---------------------------------------------------------------- trials

_NCT_RE = re.compile(r"NCT\d{8}")
_OTHER_REG_RE = re.compile(r"\b(ACTRN\d{14}|KCT\d{7}|ChiCTR[A-Z0-9\-]+|jRCT\d+|"
                           r"\d{4}-\d{6}-\d{2}-\d{2})\b", re.I)


def build_trials(keywords_path: Path, outdir: Path) -> int:
    """NCT watchlist + trial-acronym CSV, from the NCT/ACRONYM column of all three sheets."""
    import openpyxl

    wb = openpyxl.load_workbook(keywords_path, read_only=True, data_only=True)
    ncts: list[str] = []
    other_reg: list[tuple[str, str, str]] = []
    acronyms: dict[str, dict] = {}
    seen_nct: set[str] = set()

    for sheet, cfg in SHEETS.items():
        if sheet not in wb.sheetnames:
            continue
        feed = cfg["feed_key"]
        for idx, row in enumerate(wb[sheet].iter_rows(values_only=True), start=1):
            if idx < 3 or not row or not row[COL_ASSET]:
                continue
            cell = str(row[COL_TRIAL] or "")
            asset = _split_multi(row[COL_ASSET])
            company = _split_multi(row[COL_COMPANY])
            for m in _NCT_RE.findall(cell.upper()):
                if m not in seen_nct:
                    seen_nct.add(m)
                    ncts.append(m)
            for m in _OTHER_REG_RE.findall(cell):
                other_reg.append((m, feed, asset[0] if asset else "?"))
            # acronym candidates
            for tok in re.split(r"[;,]", cell):
                tok = tok.strip()
                if not tok or _NCT_RE.fullmatch(tok.upper()) or _OTHER_REG_RE.fullmatch(tok):
                    continue
                low = tok.lower()
                if low in _NOT_A_TRIAL:
                    continue
                # A token echoing this row's own asset or company is a paste artifact,
                # not a trial name (e.g. "INA03", "Base Therapeutics", "Axitinib ACC").
                if any(_norm(tok) == _norm(a) for a in asset + company):
                    continue
                if any(_norm(tok).startswith(_norm(a)) and _norm(a) for a in asset):
                    continue
                if len(tok) < 4 or not re.search(r"[A-Za-z]", tok):
                    continue
                slot = acronyms.setdefault(_norm(tok), {
                    "acronym": tok, "aliases": set(), "feed": feed,
                    "asset": asset[0] if asset else "", "company": company[0] if company else "",
                    "generic": low in _GENERIC_ACRONYMS,
                })
                slot["aliases"].add(tok)
    wb.close()

    outdir.mkdir(parents=True, exist_ok=True)
    wl = outdir / "remix_nct_watchlist.txt"
    wl.write_text(
        "# Remix curated trial watchlist — one NCT id per line.\n"
        "# Union of the NCT ID/TRIAL ACRONYM column across the AML / ACC / MYB sheets.\n"
        + "\n".join(ncts) + "\n", encoding="utf-8")

    ac = outdir / "remix_trial_acronyms.csv"
    with ac.open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["acronym", "aliases", "asset", "company", "feed", "confidence"])
        for slot in acronyms.values():
            base = slot["acronym"]
            variants = set(slot["aliases"])
            if slot["generic"]:
                # An ordinary English word matched bare tags every article containing it.
                # feeds_for_text has no per-source scoping, so only compound forms ship.
                variants = {f"{base} trial", f"{base} study"}
                if slot["asset"]:
                    variants.add(f"{base} {slot['asset']}")
            else:
                variants |= {base.replace("-", " "), base.replace(" ", "-"),
                             base.replace("-", "").replace(" ", "")}
            w.writerow([base if not slot["generic"] else f"{base} trial",
                        ";".join(sorted(v for v in variants if len(v) >= 4)),
                        slot["asset"], slot["company"], slot["feed"],
                        "low" if slot["generic"] else "high"])

    generic = [s["acronym"] for s in acronyms.values() if s["generic"]]
    print(f"build_remix_assets: wrote {len(ncts)} NCT ids -> {wl.name}")
    print(f"build_remix_assets: wrote {len(acronyms)} trial acronyms -> {ac.name}")
    if generic:
        print(f"  {len(generic)} are ordinary English words, shipped ONLY in compound form "
              f"('X trial' / 'X study' / 'X <asset>'): {sorted(generic)}")
    if other_reg:
        print(f"  NOTE {len(other_reg)} trials are registered outside ClinicalTrials.gov, so "
              f"CT.gov history-based change detection cannot see them. Loadable as trial "
              f"identity match terms; listed here so the gap is on the record:")
        for reg, feed, asset in sorted(set(other_reg)):
            print(f"       {reg:24s} {feed:4s} {asset}")
    return 0


# ---------------------------------------------------------------- alerts audit

def audit_alerts(keywords_path: Path, alerts_path: Path) -> int:
    """Cross-check the client's 245 Google Alerts against their own asset workbook.

    Read-only: emits no artifact. The alerts are ~99% redundant with the workbook, so
    their value is as an independent completeness check, not as an input."""
    import openpyxl

    wb = openpyxl.load_workbook(keywords_path, read_only=True, data_only=True)
    sheet_terms: set[str] = set()
    asset_lead: dict[str, str] = {}
    for sheet in SHEETS:
        if sheet not in wb.sheetnames:
            continue
        for idx, row in enumerate(wb[sheet].iter_rows(values_only=True), start=1):
            if idx < 3 or not row or not row[COL_ASSET]:
                continue
            for a in _split_multi(row[COL_ASSET]):
                sheet_terms.add(_norm(a))
            first = _split_multi(row[COL_ASSET])[0]
            asset_lead[_norm(first)] = first
    wb.close()

    ab = openpyxl.load_workbook(alerts_path, read_only=True, data_only=True)
    novel: list[str] = []
    matched = 0
    ws = ab["Alert Strings"]
    for idx, row in enumerate(ws.iter_rows(values_only=True), start=1):
        if idx < 2 or not row or len(row) < 3 or not row[2]:
            continue
        lead = str(row[2]).strip()
        if _norm(lead) in sheet_terms:
            matched += 1
        else:
            novel.append(lead)
    covered = set()
    if "Terms Expanded" in ab.sheetnames:
        for idx, row in enumerate(ab["Terms Expanded"].iter_rows(values_only=True), start=1):
            if idx < 2 or not row or len(row) < 3 or not row[2]:
                continue
            covered.add(_norm(row[2]))
    ab.close()

    unalerted = [v for k, v in asset_lead.items() if k not in covered]
    print(f"audit_alerts: {matched} of {matched + len(novel)} alert lead terms map to an "
          f"asset already in the workbook")
    print(f"  {len(novel)} lead terms are NOVEL (in the alerts, in no sheet):")
    for n in sorted(novel)[:40]:
        print(f"       {n}")
    print(f"  {len(unalerted)} workbook assets have NO corresponding alert:")
    for n in sorted(unalerted)[:40]:
        print(f"       {n}")
    return 0


# ---------------------------------------------------------------- cli

def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--keywords", type=Path, help="AML & ACC Keyowrds-Final (1).xlsx")
    ap.add_argument("--bookmarks", type=Path, help="Netscape bookmarks export")
    ap.add_argument("--alerts", type=Path, help="Google_Alerts_Search_Strings.xlsx")
    ap.add_argument("--outdir", type=Path, default=Path("scripts/remix_config"))
    ap.add_argument("--trials", action="store_true", help="write NCT watchlist + acronyms")
    ap.add_argument("--audit-alerts", action="store_true", help="cross-check only, no output")
    args = ap.parse_args()

    if args.audit_alerts:
        if not (args.keywords and args.alerts):
            ap.error("--audit-alerts needs --keywords and --alerts")
        return audit_alerts(args.keywords, args.alerts)
    if args.trials:
        if not args.keywords:
            ap.error("--trials needs --keywords")
        return build_trials(args.keywords, args.outdir)
    if args.bookmarks:
        return build_sources(args.bookmarks, args.outdir)
    if args.keywords:
        return build_assets(args.keywords, args.outdir)
    ap.error("one of --keywords / --bookmarks / --trials / --audit-alerts is required")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())

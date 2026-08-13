"""READ-ONLY: find the rows in an analyst keyword workbook that will silently do nothing.

The keyword sheet is the single most load-bearing piece of configuration in the platform: a row
decides both whether an article is surfaced and what band it carries, verbatim. It is also
completely unvalidated. Every failure below is silent — the loader accepts the row, the UI shows
it, and it simply never matches, or matches at a band nobody chose.

What it checks, and why each one is real (all verified against the live matcher, not assumed):

**PRIORITY blank or unrecognised.** ``load_keyword_rules_from_assets`` does
``_PRIORITY.get(priority.lower(), "medium")`` — an empty cell, a typo, or "Hi" becomes **medium**
with no warning. Under analyst-set priority the band IS the row's value, so a blank cell quietly
downgrades a high-priority asset.

**A row with no topical column.** ``settings.strict_topic_match`` (on by default) requires a hit in
asset / indication / trial_acronym. A row carrying only COMPANY (and/or OTHER) can therefore
**never** match anything, no matter what the article says. It is a dead row that looks alive.

**Terms the matcher cannot see.** ``query_builder._term_hits`` skips anything under 4 characters,
because word boundaries alone still collide with surnames and place fragments. ``BMS``, ``J&J``,
``MSD`` are inert. This script does not hardcode that rule — it asks the REAL matcher whether each
term can match its own text, so it stays correct if the guard ever changes.

**A column that is entirely inert.** Worse than one short term: every term in the column is
unmatchable, so the column contributes nothing to the AND. If that column was the row's only
topical signal, the row is dead.

**The same asset at two different priorities.** Rules are sorted high → medium → low and the first
match wins, so the higher row silently decides. Whichever the analyst meant, one of them is a lie.

**A drug sitting in the COMPANY column.** Detected mechanically, not by guessing: a COMPANY term
that appears in some other row's ASSET column is almost certainly misfiled — the exact shape of
``Futibatinib`` filed under Taiho Oncology.

**Separator hygiene.** ``;;``, a trailing ``;``, or a cell that is just whitespace produce empty
terms that are dropped without comment.

Writes nothing. Runs on a laptop as well as in the container — stdlib only (zipfile +
ElementTree), the same reason ``import_alert_criteria_from_xlsx`` avoids openpyxl.

    python scripts/lint_keyword_workbook.py "DOCS/strings breast cancer/keywords-BC_HRP-asset.xlsx"
"""
from __future__ import annotations

import re
import sys
import zipfile
from collections import defaultdict
from pathlib import Path
from xml.etree import ElementTree as ET

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

_NS = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"

#: Sheet layout. Columns are positional in every BC/KRAS workbook shipped so far.
_COLUMNS = {
    "A": "ASSET", "B": "INDICATION", "C": "TRIAL ACRONYM",
    "D": "COMPANY", "E": "OTHER", "F": "PRIORITY", "G": "GROUP",
}
#: The columns strict_topic_match accepts as a topical signal (query_builder.py).
_TOPICAL = ("ASSET", "INDICATION", "TRIAL ACRONYM")
#: What the loader recognises; anything else silently becomes "medium".
_VALID_PRIORITY = {"high", "medium", "low"}


def read_sheet(path: Path) -> list[dict[str, str]]:
    """Rows as {COLUMN NAME: value}. Stdlib only — openpyxl is not installed in the app image."""
    z = zipfile.ZipFile(path)
    shared: list[str] = []
    if "xl/sharedStrings.xml" in z.namelist():
        for si in ET.fromstring(z.read("xl/sharedStrings.xml")).findall(f"{_NS}si"):
            shared.append("".join(t.text or "" for t in si.iter(f"{_NS}t")))
    sheet = sorted(n for n in z.namelist() if re.match(r"xl/worksheets/sheet\d+\.xml$", n))[0]
    rows = []
    for row in ET.fromstring(z.read(sheet)).iter(f"{_NS}row"):
        cells: dict[str, str] = {}
        for c in row.findall(f"{_NS}c"):
            col = re.match(r"([A-Z]+)", c.get("r") or "A").group(1)
            v = c.find(f"{_NS}v")
            if c.get("t") == "s" and v is not None:
                val = shared[int(v.text)]
            elif c.get("t") == "inlineStr":
                val = "".join(t.text or "" for t in c.iter(f"{_NS}t"))
            else:
                val = v.text if v is not None else None
            if col in _COLUMNS:
                cells[_COLUMNS[col]] = (val or "").strip()
        rows.append(cells)
    return rows


def _terms(cell: str) -> list[str]:
    """Split a cell on ';' the way the loader does, keeping empties visible to the caller."""
    return [t.strip() for t in (cell or "").split(";")]


def _is_inert(term: str) -> bool:
    """True when the live matcher cannot match this term even against itself.

    Asks ``query_builder._term_hits`` rather than re-encoding its >=4-char rule, so this check
    cannot drift from the matcher it is describing.
    """
    from app.query_builder import _term_hits
    return not _term_hits(term, [term])


def lint(path: Path) -> int:
    rows = read_sheet(path)
    if not rows:
        print(f"lint_keyword_workbook: {path} is empty.")
        return 1
    header, data = rows[0], rows[1:]
    print(f"\nlint_keyword_workbook — {path.name}")
    print(f"  {len(data)} data rows, columns: {', '.join(v for v in header.values() if v)}\n")

    problems: list[tuple[str, str]] = []          # (severity, message)
    asset_priority: dict[str, set[str]] = defaultdict(set)
    all_assets: set[str] = set()
    company_terms: dict[str, list[int]] = defaultdict(list)

    for i, r in enumerate(data, start=2):         # spreadsheet row numbers
        if not any(r.get(c) for c in _COLUMNS.values()):
            continue
        prio = (r.get("PRIORITY") or "").lower().strip()
        label = (r.get("ASSET") or r.get("COMPANY") or r.get("INDICATION") or "?")[:40]

        # 1. priority
        if not prio:
            problems.append(("HIGH", f"row {i} ({label}): PRIORITY is blank — the loader will "
                                     f"silently make this MEDIUM"))
        elif prio not in _VALID_PRIORITY:
            problems.append(("HIGH", f"row {i} ({label}): PRIORITY {prio!r} is not "
                                     f"high/medium/low — silently becomes MEDIUM"))

        # 2/3/4. per-column term health
        populated_topical = []
        for col in ("ASSET", "INDICATION", "TRIAL ACRONYM", "COMPANY", "OTHER"):
            raw = r.get(col) or ""
            if not raw.strip():
                continue
            parts = _terms(raw)
            if any(p == "" for p in parts):
                problems.append(("LOW", f"row {i} ({label}): {col} has an empty segment "
                                        f"(stray ';' or ';;') — that term is dropped"))
            real = [p for p in parts if p]
            inert = [p for p in real if _is_inert(p)]
            if real and len(inert) == len(real):
                problems.append(("HIGH", f"row {i} ({label}): every {col} term is UNMATCHABLE "
                                         f"({', '.join(repr(t) for t in inert[:4])}) — the "
                                         f"matcher skips terms under 4 chars, so this column "
                                         f"contributes nothing"))
            elif inert:
                problems.append(("LOW", f"row {i} ({label}): {col} term(s) never match: "
                                        f"{', '.join(repr(t) for t in inert[:4])}"))
            if col in _TOPICAL:
                populated_topical.append(col)
            if col == "ASSET":
                for p in real:
                    all_assets.add(p.lower())
                    if prio:
                        asset_priority[p.lower()].add(prio)
            if col == "COMPANY":
                for p in real:
                    company_terms[p.lower()].append(i)

        # 2. a row with no topical column can never match under strict_topic_match
        if not populated_topical and (r.get("COMPANY") or r.get("OTHER")):
            problems.append(("HIGH", f"row {i} ({label}): no ASSET / INDICATION / TRIAL ACRONYM. "
                                     f"strict_topic_match means this row can NEVER match"))

    # 5. same asset, two priorities
    for asset, prios in sorted(asset_priority.items()):
        if len(prios) > 1:
            problems.append(("HIGH", f"asset {asset!r} is listed at BOTH "
                                     f"{'/'.join(sorted(prios))} — rules sort high->low and the "
                                     f"first match wins, so the higher one silently decides"))

    # 6. a drug filed under COMPANY
    for term, at_rows in sorted(company_terms.items()):
        if term in all_assets:
            problems.append(("MED", f"{term!r} appears in COMPANY (row(s) "
                                    f"{', '.join(map(str, at_rows))}) but is an ASSET elsewhere "
                                    f"— likely misfiled, and it over-constrains that row's AND"))

    order = {"HIGH": 0, "MED": 1, "LOW": 2}
    problems.sort(key=lambda p: order[p[0]])
    if not problems:
        print("  [PASS] no silent failures found.\n")
        return 0
    counts = {s: sum(1 for x, _ in problems if x == s) for s in ("HIGH", "MED", "LOW")}
    print(f"  {counts['HIGH']} HIGH · {counts['MED']} MED · {counts['LOW']} LOW\n")
    for sev, msg in problems:
        print(f"  [{sev:<4}] {msg}")
    print("\n  HIGH = the row does not do what the sheet says it does.\n")
    return 1 if counts["HIGH"] else 0


def lint_assets_json(path: Path) -> int:
    """Lint the file the loader ACTUALLY reads.

    The workbook is what an analyst edits; ``bc_config/assets.json`` is what
    ``load_keyword_rules_from_assets`` turns into keyword rules. They can disagree — a corrupted
    spreadsheet export is harmless if the JSON is intact, and a clean spreadsheet is worthless if
    the JSON was never regenerated. Only this file decides what the platform matches on.
    """
    import json
    from collections import defaultdict

    raw = json.loads(path.read_text(encoding="utf-8"))
    assets = raw if isinstance(raw, list) else raw.get("assets", [])
    print(f"\nlint_keyword_workbook — {path.name} (the LOADER'S INPUT)")
    print(f"  {len(assets)} asset entries\n")

    problems: list[tuple[str, str]] = []
    by_name: dict[str, set[str]] = defaultdict(set)

    for i, a in enumerate(assets, start=1):
        name = str(a.get("asset") or "").strip()
        company = str(a.get("company") or "").strip()
        prio = str(a.get("priority") or "").strip().lower()

        if not name:
            problems.append(("HIGH", f"entry {i}: no 'asset' value — nothing to match on"))
            continue
        if prio not in _VALID_PRIORITY:
            problems.append(("HIGH", f"{name!r} ({company or 'no company'}): priority "
                                     f"{a.get('priority')!r} is not high/medium/low — "
                                     f"load_keyword_rules_from_assets silently makes it MEDIUM"))
        else:
            by_name[name.lower()].add(prio)

        # An entry whose asset field is really a RECEPTOR/BIOMARKER phrase, not a drug. Matched on
        # the receptor tokens plus a +/- sign rather than "contains punctuation": real asset codes
        # are full of punctuation and digits (ABBV-400, 177Lu-FAP, HER2 appears inside legitimate
        # names), so a looser rule flags half the sheet. The AND is asset+company, so such a row
        # matches almost nothing and quietly pollutes the tracked-entity vocabulary.
        if re.search(r"\b(ER|PR|HR|HER2)\s*[+\-]", name, re.I) and len(name) < 30:
            problems.append(("MED", f"{name!r} is a receptor/biomarker phrase, not a drug "
                                    f"(company={company!r}) — it belongs in the INDICATION "
                                    f"vocabulary, not the asset list"))

        terms = [t.strip() for t in re.split(r"[;/]", name) if t.strip()]
        inert = [t for t in terms if _is_inert(t)]
        if terms and len(inert) == len(terms):
            problems.append(("HIGH", f"{name!r}: every term is UNMATCHABLE ({', '.join(inert)}) "
                                     f"— the matcher skips terms under 4 chars"))
        elif inert:
            problems.append(("LOW", f"{name!r}: term(s) never match: {', '.join(repr(t) for t in inert)}"))

    for nm, prios in sorted(by_name.items()):
        if len(prios) > 1:
            problems.append(("HIGH", f"{nm!r} appears at BOTH {'/'.join(sorted(prios))} — rules "
                                     f"sort high->low and the first match wins"))

    order = {"HIGH": 0, "MED": 1, "LOW": 2}
    problems.sort(key=lambda p: order[p[0]])
    counts = {s: sum(1 for x, _ in problems if x == s) for s in ("HIGH", "MED", "LOW")}
    if not problems:
        print("  [PASS] no silent failures found.\n")
        return 0
    print(f"  {counts['HIGH']} HIGH · {counts['MED']} MED · {counts['LOW']} LOW\n")
    shown = 0
    for sev, msg in problems:
        if sev == "LOW" and shown > 40:
            continue
        print(f"  [{sev:<4}] {msg}")
        shown += 1
    if len(problems) > shown:
        print(f"  … {len(problems) - shown} more")
    print("\n  HIGH = the entry does not do what the sheet says it does.\n")
    return 1 if counts["HIGH"] else 0


def main() -> int:
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    if not args:
        print("usage: lint_keyword_workbook.py <workbook.xlsx | assets.json>")
        return 2
    p = Path(args[0])
    if not p.exists():
        print(f"lint_keyword_workbook: no such file: {p}")
        return 2
    return lint_assets_json(p) if p.suffix.lower() == ".json" else lint(p)


if __name__ == "__main__":
    sys.exit(main())

"""Compile a client keyword workbook into an indication pack. Nothing is guessed.

A client hands over a spreadsheet. Today that becomes a bespoke project: somebody reads the
sheets, decides what each one means, and hand-loads them. Every judgement made in that step is
invisible afterwards — which is how a sheet of BC_HRP breast-cancer assets nearly got merged into
a KRAS feed, and how a sheet of trial IDs nearly became keyword rules.

So this compiler makes exactly one structural promise: **it decides nothing.** A mapping file,
written by a person, declares which sheet is which artefact, which columns carry what, and which
feed the rows target. Anything not declared is IGNORED and REPORTED — never inferred, never
defaulted. Run it once with ``--emit-mapping`` and it proposes a skeleton from the real sheet
names with every ``artefact`` left null, so the file cannot be used until a human has filled the
semantics in.

    python scripts/compile_workbook_to_pack.py client.xlsx --emit-mapping > mapping.json
    #   ... a human fills in feed_key and each sheet's artefact ...
    python scripts/compile_workbook_to_pack.py client.xlsx --mapping mapping.json --out packs/AML

It writes FILES, never rows. `apply_indication_pack.py` is the only thing that touches a database,
and it runs against the pack — so the workbook's semantics stop here and never reach the runtime.

**It fails CLOSED.** Every one of these refuses the whole pack rather than emitting a partial one:

* a declared sheet that is not in the workbook, or a declared column not in its header row — this
  is the shifted-column trap, and it is not hypothetical: a misaligned paste once put Abbott's
  ``Absorb`` coronary stent into an oncology feed's asset terms, where it word-boundary-matched
  the ordinary English word "absorb" and cross-routed cardiology articles for weeks;
* any term that lands in ``load_keyword_rules_from_assets._META_STOP``. The loader treats that set
  as a runtime FILTER and silently drops the term; at 1,611 rules a silent drop is invisible, so
  here it is an ASSERTION that fails the pack with a sheet and row number;
* a row whose asset terms all clean away to nothing — the loader counts these as ``no_terms`` and
  exits 0, so the rows vanish with a successful-looking load;
* two rows that produce the same slug — the loader ``skip``s the second one, silently;
* a priority value that is not high/medium/low. Priority is the client's own landscape judgement
  and is inherited verbatim by every article the rule bands. Guessing one is not a small error.

**The 2-row banner.** Client workbooks routinely carry a title/date banner above the real header,
so ``header_row`` is a required, explicit number per sheet — never sniffed. Reading the banner as
the header is what makes a parse report exactly two extra rows per sheet and every column name
wrong at once.

**Cell semantics**, matching the runtime: ``;`` inside a cell is OR; separate populated columns
AND together. That is `query_builder`'s existing contract, restated here so the compiler and the
matcher cannot drift.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

#: Artefacts a sheet may be declared as. Deliberately a closed set — an unrecognised artefact name
#: is a typo, and a typo that fell through to "ignore" would drop a whole sheet silently.
ARTEFACTS = ("keyword_rules", "watchlist", "keyword_terms", "trial_acronyms", "sources", "ignore")

#: Trial-registry namespaces. An ID that matches none of these fails the pack rather than being
#: coerced into an NCT — `landscape_trials.nct_id` is NCT-hardcoded today (Phase 7), so a coerced
#: EU CTIS number would be stored as though it were an NCT and never resolve.
_REGISTRIES = (
    ("NCT",   re.compile(r"^NCT\d{8}$", re.I)),
    ("CTIS",  re.compile(r"^\d{4}-\d{6}-\d{2}(-\d{2})?$")),
    # China CDE (chinadrugtrials.org.cn) issues CTR + 8 digits. Present in real client rosters —
    # five rows of the first workbook this compiler was run against — and NOT the same thing as
    # ChiCTR, which is the WHO-affiliated academic registry with its own numbering.
    ("CTR",   re.compile(r"^CTR\d{8}$", re.I)),
    ("ICTRP", re.compile(r"^(ISRCTN\d+|ChiCTR[A-Z0-9-]+|JPRN-[A-Za-z0-9]+|EUCTR[\d-]+[A-Z]{2}"
                         r"|CTRI/\d{4}/\d{2,3}/\d+|ACTRN\d+|NL\d+|DRKS\d+|KCT\d+|TCTR\d+)$", re.I)),
    ("JRCT",  re.compile(r"^jRCT[0-9a-z]+$", re.I)),
)

#: Longest plausible match term. INNs, code names, company names and trial acronyms all sit
#: far under this; anything longer is prose that wandered into a data row.
_MAX_TERM_CHARS = 120

_VALID_PRIORITY = {"high", "medium", "low"}
_FEED_KEY = re.compile(r"^[A-Z][A-Z0-9_]{0,31}$")

#: Logical column names a keyword_rules sheet may declare. Exactly the runtime's term columns
#: (`query_builder._TOPICAL_COLUMNS` plus `company`) and the two scalar attributes. A declaration
#: naming anything else is REFUSED rather than ignored — a column mapped to a name the compiler
#: does not understand would be read out of the sheet and then quietly dropped, which is the
#: precise failure mode this whole tool exists to make impossible.
_RULE_TERM_COLUMNS = ("asset", "indication", "company", "trial_acronym", "trial_id")
_RULE_SCALARS = ("priority", "group")
_ARTEFACT_COLUMNS = {
    "keyword_rules": set(_RULE_TERM_COLUMNS) | set(_RULE_SCALARS),
    "watchlist": {"trial_id"},
    "keyword_terms": {"term"},
    "trial_acronyms": {"trial_acronym"},
    "sources": {"url", "name", "source_type"},
}

#: Names that are a PLACEHOLDER, not an asset. A client roster legitimately contains programs whose
#: compound name is not public; the row's real identity is its company. They must never be collapsed
#: into one rule by slug (which is what happens when they all mint from the same literal string),
#: and the compiler must not pick the replacement itself — that is the client's call.
_PLACEHOLDER = {
    "name undisclosed", "undisclosed", "not disclosed", "n/a", "na", "tbd", "unknown",
    "confidential", "not applicable", "-", "--",
}


# ----------------------------------------------------------------- I/O boundary
def read_sheets(path: Path) -> dict[str, list[list]]:
    """Every sheet as a list of raw rows. The ONLY function here that touches openpyxl.

    Kept separate so the whole compile path is testable with plain lists — the validation logic is
    where the defects live, and it must not be reachable only through a binary file format.
    """
    try:
        from openpyxl import load_workbook
    except ImportError:  # pragma: no cover — declared in requirements.txt, present in the image
        raise SystemExit(
            "compile_workbook_to_pack: openpyxl is required to READ a workbook.\n"
            "It is in requirements.txt, so run this inside the api container:\n"
            "  docker compose -p pharmaci_staging run --rm --no-deps api "
            "python scripts/compile_workbook_to_pack.py ...")
    wb = load_workbook(path, read_only=True, data_only=True)
    return {
        name: [list(r) for r in wb[name].iter_rows(values_only=True)]
        for name in wb.sheetnames
    }


# ----------------------------------------------------------------- mapping
def emit_mapping_skeleton(sheets: dict[str, list[list]]) -> dict:
    """Propose a mapping from the workbook's real shape, deciding NOTHING.

    ``feed_key`` is null and every ``artefact`` is null, so the skeleton is unusable until a human
    fills them in — which is the point. ``header_row`` is proposed as the first row that looks like
    a header (several non-empty text cells, no long prose), and the rows above it are echoed back
    as ``_banner_preview`` so the person editing the file can SEE what they are skipping rather
    than trusting a heuristic they cannot inspect.
    """
    out: dict = {
        "_README": "Fill in feed_key and every sheet's artefact. Nothing is inferred. "
                   f"artefact must be one of: {', '.join(ARTEFACTS)}",
        "feed_key": None,
        "pack_version": 1,
        "sheets": [],
    }
    for name, rows in sheets.items():
        guess = _propose_header_row(rows)
        header = rows[guess - 1] if 0 < guess <= len(rows) else []
        out["sheets"].append({
            "sheet": name,
            "artefact": None,
            "header_row": guess,
            "_banner_preview": [
                [str(c) for c in r[:6] if c is not None] for r in rows[:max(0, guess - 1)]
            ],
            "_detected_columns": [str(c).strip() for c in header if c is not None and str(c).strip()],
            "columns": {},
            "_row_count": max(0, len(rows) - guess),
        })
    return out


def _propose_header_row(rows: list[list]) -> int:
    """1-indexed best guess at the header row. A PROPOSAL for a human to confirm, never a default.

    A header row has several short non-empty text cells. A banner is typically one or two populated
    cells of longer prose. Looks only at the first eight rows — a header further down than that is
    a workbook whose shape a person needs to look at anyway.
    """
    best, best_score = 1, -1.0
    for i, row in enumerate(rows[:8], start=1):
        cells = [str(c).strip() for c in row if c is not None and str(c).strip()]
        if len(cells) < 2:
            continue
        short = sum(1 for c in cells if len(c) <= 40)
        score = len(cells) + short - (sum(len(c) for c in cells) / 200.0)
        if score > best_score:
            best, best_score = i, score
    return best


def validate_mapping(mapping: dict, sheets: dict[str, list[list]]) -> list[str]:
    """Everything wrong with the mapping, before a single cell is read. Empty list = usable."""
    errs: list[str] = []
    feed = (mapping.get("feed_key") or "")
    if not feed:
        errs.append("feed_key is not set — the mapping must say which feed these rows target. "
                    "This is the question that must never be answered by inference.")
    elif not _FEED_KEY.match(str(feed)):
        errs.append(f"feed_key {feed!r} is not a valid registry key ([A-Z][A-Z0-9_]{{0,31}})")

    decls = mapping.get("sheets")
    if not isinstance(decls, list) or not decls:
        errs.append("mapping has no 'sheets' list")
        return errs

    seen: set[str] = set()
    for d in decls:
        name = d.get("sheet")
        if not name:
            errs.append("a sheet declaration has no 'sheet' name")
            continue
        if name in seen:
            errs.append(f"sheet {name!r} is declared twice")
        seen.add(name)
        if name not in sheets:
            errs.append(f"sheet {name!r} is declared but not in the workbook "
                        f"(workbook has: {', '.join(sorted(sheets))})")
            continue
        art = d.get("artefact")
        if art is None:
            errs.append(f"sheet {name!r} has artefact: null — a human must say what it is")
            continue
        if art not in ARTEFACTS:
            errs.append(f"sheet {name!r} declares unknown artefact {art!r} "
                        f"(one of: {', '.join(ARTEFACTS)})")
            continue
        if art == "ignore":
            continue
        hr = d.get("header_row")
        if not isinstance(hr, int) or hr < 1:
            errs.append(f"sheet {name!r} needs an explicit integer header_row (1-indexed). "
                        "Client workbooks carry banner rows above the header; sniffing it is how "
                        "every column name comes out wrong at once.")
            continue
        rows = sheets[name]
        if hr > len(rows):
            errs.append(f"sheet {name!r} header_row={hr} is past the end ({len(rows)} rows)")
            continue
        header = [str(c).strip() if c is not None else "" for c in rows[hr - 1]]
        cols = d.get("columns") or {}
        if not cols:
            errs.append(f"sheet {name!r} declares no column mapping")
        known = _ARTEFACT_COLUMNS.get(art, set())
        for logical, actual in cols.items():
            if logical not in known:
                errs.append(
                    f"sheet {name!r}: {logical!r} is not a column a {art!r} sheet understands "
                    f"(one of: {', '.join(sorted(known))}). It would be read out of the sheet and "
                    "then dropped — exactly the silent loss this compiler exists to prevent.")
                continue
            if actual not in header:
                errs.append(
                    f"sheet {name!r}: column {actual!r} (for {logical!r}) is not in header row "
                    f"{hr}. Found: {[h for h in header if h][:12]}")
    # Every sheet in the workbook must be accounted for — silence about a sheet is the one thing
    # this tool must never do.
    for name in sheets:
        if name not in seen:
            errs.append(f"sheet {name!r} exists in the workbook but is not declared. Declare it "
                        "with artefact 'ignore' if it is genuinely not needed.")
    return errs


# ----------------------------------------------------------------- cells
def split_cell(value) -> list[str]:
    """One cell -> its OR-terms. ``;`` is the separator, matching the runtime's contract."""
    if value is None:
        return []
    return [t.strip() for t in str(value).split(";") if t.strip()]


def _rows_of(sheet_rows: list[list], decl: dict) -> list[tuple[int, dict[str, list[str]]]]:
    """(1-indexed sheet row number, {logical column: [terms]}) for every data row."""
    hr = decl["header_row"]
    header = [str(c).strip() if c is not None else "" for c in sheet_rows[hr - 1]]
    idx = {logical: header.index(actual) for logical, actual in (decl.get("columns") or {}).items()}
    # Declared, never sniffed — same contract as header_row. Client sheets park notes and
    # instructions in data rows BELOW the header, where no banner heuristic can see them; the
    # first real workbook had a 4,787-character "MOA Key words: ..." block in row 2. Skipping is
    # a decision about what the sheet means, so it belongs in the mapping a person wrote.
    skip = {int(x) for x in (decl.get("skip_rows") or [])}

    # ROW FILTER — one normalized sheet can hold several feeds' rows. The Remix workbook keeps all
    # 464 immutable client rows in `01_Client_Original` with a `SOURCE_SHEET` column naming which
    # of AML / ACC / MYB each belongs to. Declaring the filter is what lets three packs be compiled
    # from one sheet WITHOUT the compiler inferring which feed a row is for — the single decision
    # this tool must never make on its own.
    rf = decl.get("row_filter") or {}
    rf_col = rf.get("column")
    rf_val = str(rf.get("equals") or "").strip()
    rf_idx = header.index(rf_col) if rf_col and rf_col in header else None
    if rf_col and rf_idx is None:
        raise KeyError(f"row_filter column {rf_col!r} is not in the header row")

    # REQUIRE PRIORITY — "only exact High, Medium and Low rows are executable". The client sheets
    # carry a reference-only row (row 2 of each: an indication with NO priority) that must never
    # become a condition on every rule. Rows without a priority are dropped and COUNTED, never
    # dropped silently: an excluded client row is something the caller has to be able to see.
    need_prio = bool(decl.get("require_priority"))
    prio_idx = idx.get("priority")

    out, excluded = [], 0
    for n, raw in enumerate(sheet_rows[hr:], start=hr + 1):
        if n in skip:
            continue
        if rf_idx is not None:
            v = raw[rf_idx] if rf_idx < len(raw) else None
            if str(v or "").strip() != rf_val:
                continue
        if need_prio:
            pv = raw[prio_idx] if (prio_idx is not None and prio_idx < len(raw)) else None
            if not str(pv or "").strip():
                excluded += 1
                continue
        cells = {
            logical: split_cell(raw[i] if i < len(raw) else None)
            for logical, i in idx.items()
        }
        if any(v for v in cells.values()):
            out.append((n, cells))
    if excluded:
        decl["_excluded_no_priority"] = excluded
    return out


# ----------------------------------------------------------------- artefacts
def _slugify(text: str, prefix: str = "asset") -> str:
    """Byte-identical to ``load_keyword_rules_from_assets._slugify``.

    Restated rather than imported because that module imports ``app.database`` at module scope and
    therefore needs a live DSN, which a pure file-to-file compiler must not. The two MUST agree —
    the slug a pack owns its rows by is minted here and re-minted there — so a fixture pins them
    equal rather than trusting this comment.
    """
    base = re.sub(r"[^a-z0-9]+", "-", (text or "").lower()).strip("-")[:40] or "x"
    return f"{prefix}-{base}-{hashlib.md5((text or '').encode('utf-8')).hexdigest()[:6]}"


def _union_into(entry: dict, cells: dict) -> str:
    """Fold a duplicate row's terms into an already-emitted entry. Returns what it added.

    Union, not replace. Two rows for one asset may each carry a spelling the other lacks — row 10
    of the first real workbook had a trial ID that row 171 did not — so dropping the second row
    wholesale would lose it.

    The per-column groups are kept on the entry under ``_groups`` and the google_string is rebuilt
    from them. Reading the terms back out of the query string instead would mean parsing what we
    just generated, which breaks the moment a term contains a quote or a paren — and BC already
    has ``"(Z)-endoxifen"``.
    """
    added: list[str] = []
    groups = entry["_groups"]
    for col in _RULE_TERM_COLUMNS:
        for t in cells.get(col) or []:
            if t not in groups.setdefault(col, []):
                groups[col].append(t)
                added.append(f"{col}:{t}")
    if added:
        entry["google_string"] = _google(groups)
        if groups.get("company"):
            entry["company"] = "; ".join(groups["company"])
    return ", ".join(added)


def _google(groups: dict[str, list[str]]) -> str:
    """Populated columns AND together; terms within a column OR. The runtime's contract."""
    return " AND ".join(
        "(" + " OR ".join(f'"{t}"' for t in groups[c]) + ")"
        for c in _RULE_TERM_COLUMNS if groups.get(c))


def compile_keyword_rules(name: str, rows, meta_stop: set[str],
                          on_priority_conflict: str = "refuse",
                          ) -> tuple[list[dict], list[str]]:
    """Rows -> assets.json entries. Every silent drop in the loader becomes an error here."""
    out: list[dict] = []
    errs: list[str] = []
    slugs: dict[str, tuple[int, str, int]] = {}
    termsets: dict[str, dict[str, tuple[str, ...]]] = {}
    merged = 0
    conflicts: list[str] = []
    for n, cells in rows:
        assets = cells.get("asset") or []
        companies = cells.get("company") or []
        prio_cell = cells.get("priority") or []
        all_terms = [t for col in _RULE_TERM_COLUMNS for t in (cells.get(col) or [])]
        if not all_terms:
            errs.append(f"{name} row {n}: no term in any column. A rule must name something.")
            continue

        # A PLACEHOLDER asset name ("Name undisclosed") is a real, common row: the client is
        # tracking a program whose compound name is not public. It must not be treated as an
        # asset — every such row mints the same slug from the same literal string, so the loader
        # keeps the first and silently skips the rest, collapsing forty rows into one.
        #
        # Owner's decision (2026-08-17): keep the row, and key it on the COMPANY, carrying the
        # indication and the priority through unchanged. That is the identity the client actually
        # supplied, and it is what makes the row addressable — "any KRAS-scoped news from this
        # company" is exactly the monitor an undisclosed program needs.
        held = [t for t in assets if t.strip().lower() in _PLACEHOLDER]
        if held:
            if not companies:
                errs.append(
                    f"{name} row {n}: asset {held[0]!r} is a placeholder AND there is no company "
                    "to key the rule on, so the row has no identity at all. Supply a company or "
                    "drop the row — the compiler will not invent one.")
                continue
            # Drop the placeholder from the match terms. Leaving it in would make the rule
            # match the literal words "name undisclosed" in article text.
            assets = [t for t in assets if t.strip().lower() not in _PLACEHOLDER]
            cells = {**cells, "asset": assets}
            all_terms = [t for col in _RULE_TERM_COLUMNS for t in (cells.get(col) or [])]
            placeholder_row = True
        else:
            placeholder_row = False

        bad = [t for t in all_terms if t.strip().lower() in meta_stop]
        if bad:
            errs.append(
                f"{name} row {n}: term(s) {bad} are in the meta/common-word stop set. The loader "
                "would DROP them silently; at workbook scale that is invisible. Almost always a "
                "shifted column — check that the header row is right.")
            continue

        # The floor kills a COLUMN, not a term. `_term_hits` is an any() over the column's terms,
        # so a short token sitting beside a long one is harmless — it simply never fires, while
        # the long one still satisfies the column. Only a column whose EVERY term is under the
        # floor can never be satisfied, and because columns AND together that one dead column
        # makes the whole rule inert.
        #
        # Checking per-term across all columns instead — as this did first — refuses good rows:
        # it rejected `BMS-986523;BMS986523;BMS 986523` because the COMPANY column happened to
        # read `Bristol Myers Squibb;BMS`, and `GD-2;GD2;GD 2;GD-4;GD4;GD 4` because three of its
        # six spellings are three characters. Both columns match perfectly well.
        #
        # Same predicate as verify_indication and repair_unmatchable_columns — one definition of
        # "unmatchable", or the authoring tool and the runtime disagree about what is loadable.
        # PROSE IS NOT A TERM. Row 2 of the first real workbook held a 4,787-character
        # instructions block in the INDICATION column — "MOA Key words: ... Indication Keywords:
        # PDAC: ..." — a note the client parked in the first data row. It sits BELOW the header,
        # so the banner check cannot see it, and it compiled straight into a keyword rule whose
        # match term was the whole essay.
        #
        # No drug, company, indication or trial name is this long. A cell that is means the sheet
        # is carrying documentation in a data row, and the only safe reading is to stop and say so.
        longest = max(((len(t), col, t) for col in _RULE_TERM_COLUMNS
                       for t in (cells.get(col) or [])), default=(0, "", ""))
        if longest[0] > _MAX_TERM_CHARS:
            errs.append(
                f"{name} row {n}: the {longest[1]!r} column holds a {longest[0]}-character value — "
                "that is prose, not a term, and it would become the rule's match string verbatim. "
                "Almost always a notes/instructions row sitting below the header. Declare a later "
                f"header_row or delete the row. Starts: {longest[2][:70]!r}")
            continue

        dead_cols = {
            col: terms for col in _RULE_TERM_COLUMNS
            if (terms := [t.strip() for t in (cells.get(col) or []) if t.strip()])
            and _unmatchable(terms)
        }
        if dead_cols:
            errs.append(
                f"{name} row {n}: column(s) {dict(dead_cols)} have NO term at or above the "
                "matcher's 4-character floor, so the column can never be satisfied. Columns AND "
                "together, so the whole rule would be inert — configured-looking and matching "
                "nothing. Add a longer spelling (the full company name, the full trial name).")
            continue

        prio = (prio_cell[0].strip().lower() if prio_cell else "")
        if prio and prio not in _VALID_PRIORITY:
            errs.append(
                f"{name} row {n}: priority {prio_cell[0]!r} is not high/medium/low. Priority is "
                "the client's landscape judgement and is inherited verbatim as the article's "
                "band — it is never inferred here.")
            continue

        # The display name IS the slug source, so a placeholder row must be named by its company
        # and indication — that combination is unique per row where the literal "Name undisclosed"
        # is shared by every one of them.
        if placeholder_row:
            scope = (cells.get("indication") or [])
            display = " / ".join(companies) + (f" — {scope[0]}" if scope else "") + " (undisclosed)"
        elif assets:
            display = assets[0]
        else:
            # NO ASSET COLUMN. Taking `all_terms[0]` here was wrong and actively dangerous: the
            # first term for an asset-less row is its COMPANY, so every row naming the same company
            # collapsed onto one slug. On the Remix workbook that manufactured 15 false "priority
            # conflicts" in AML — rows like
            #     AbbVie  trials NCT04086264;NCT03386513;...  High
            #     AbbVie  trial  NCT06068868                  Low
            # are DIFFERENT client rules (these trials matter more than that one), not one rule
            # typed twice. Merging them would have promoted Low to High, which the client spec
            # forbids outright, and the workbook's own declared "priority mismatches: zero" was
            # right all along.
            #
            # A row's identity is its WHOLE term set, so the display name is built from the most
            # specific columns first (a trial id names one study; a company names hundreds). The
            # hash in `_slugify` then separates rows that share a prefix.
            bits: list[str] = []
            for col in ("trial_id", "trial_acronym", "indication", "company"):
                vals = cells.get(col) or []
                if vals:
                    bits.append(vals[0])
            display = " | ".join(bits[:3]) or all_terms[0]
        slug = _slugify(display)
        # The row's FULL identity, order-insensitive: `;` is OR, so a re-ordered cell is the same
        # rule. This is what "duplicate" has to mean.
        # The DISCRIMINATORS — the dimensions that make two rows different RULES rather than the
        # same rule written twice. Asset is deliberately excluded: two rows naming the same drug
        # with different synonym coverage ("Sotorasib" vs "Sotorasib;AMG-510") are one rule whose
        # terms should be UNIONED. But a different company, indication or trial means the client
        # is scoping something else, and merging would delete a rule they wrote.
        myterms = {c: tuple(sorted(t.lower() for t in (cells.get(c) or [])))
                   for c in ("company", "indication", "trial_id", "trial_acronym")}

        # DISAMBIGUATE rather than merge when two rows share a display name but differ in terms.
        # Rows 220 and 222 of the Remix AML sheet both name "CD123/CD33 CART cells" but belong to
        # DIFFERENT companies (Chongqing Precision Biotech vs Essen Biotech). Merging on the old
        # "same priority" test silently deleted one client rule. A slug is an identity, so when the
        # identity genuinely differs the slug must too.
        if slug in slugs and termsets.get(slug) != myterms:
            for extra in (companies[:1] + [(cells.get("trial_id") or [""])[0]]):
                if extra:
                    cand = _slugify(f"{display} — {extra}")
                    if cand not in slugs:
                        display, slug = f"{display} — {extra}", cand
                        break
            else:
                n_try = 2
                while _slugify(f"{display} #{n_try}") in slugs:
                    n_try += 1
                display, slug = f"{display} #{n_try}", _slugify(f"{display} #{n_try}")

        if slug in slugs:
            prev_row, prev_prio, prev_i = slugs[slug]
            # A duplicate is only a CONFLICT if the two rows disagree about something that
            # changes behaviour. Measured on the first real workbook, the two kinds look
            # identical in a diff and are not:
            #
            #   TNG260 at rows 78 and 95 — 'TNG260;TNG 260;TNG-260' vs 'TNG260;TNG-260;TNG 260'.
            #     Same terms, different ORDER. `;` is OR, so order carries no meaning: the rows
            #     are the same rule typed twice. Union them and move on.
            #   AN4035 at rows 10 and 171 — same asset and company, but 'high' vs 'Medium'.
            #     That is the client asserting two different bands for one asset, and the band is
            #     inherited verbatim by every article the rule admits. Picking one would be
            #     choosing their landscape judgement for them. Refuse and name both values.
            if prio == prev_prio:
                prev = out[prev_i]
                grew = _union_into(prev, cells)
                merged += 1
                if grew:
                    prev["_merged_note"] = f"row {n} merged in: {grew}"
                continue
            # Two placeholder rows for the same company AND indication AND priority describe the
            # same monitor: the rule matches on the company name, so both would select an
            # identical set of articles. Collapsing them is lossless, and it is the honest reading
            # of a sheet that lists two undisclosed programs at one company — we cannot tell them
            # apart because the client did not name them.
            #
            # A DIFFERENT priority is a real conflict and is never collapsed: the band is
            # inherited verbatim by every article the rule admits, so silently picking one would
            # be choosing the client's landscape judgement for them.
            # DEFAULT is refuse, and that default is the important part: the band is inherited
            # verbatim by every article the rule admits, so resolving a conflict silently means
            # choosing the client's landscape judgement for them.
            #
            # A mapping may DECLARE `"on_priority_conflict": "strongest"`, which keeps the
            # decision where every other decision in this compiler lives — in a file a person
            # wrote and a reviewer can read — rather than buried in code. "strongest" errs toward
            # surfacing: over-banding one asset costs a little noise, under-banding it loses the
            # news entirely, and priority applies to future news only, so it is reversible.
            if on_priority_conflict == "strongest":
                rank = {"high": 0, "medium": 1, "low": 2}
                prev = out[prev_i]
                _union_into(prev, cells)
                if rank.get(prio, 3) < rank.get(prev_prio, 3):
                    prev["priority"] = prio
                    slugs[slug] = (prev_row, prio, prev_i)
                conflicts.append(f"row {n} vs {prev_row} ({prev_prio or 'unset'}/"
                                 f"{prio or 'unset'}) -> {prev.get('priority')}")
                continue
            errs.append(
                f"{name} row {n}: {display!r} duplicates row {prev_row}, and the two rows "
                f"disagree on PRIORITY ({prev_prio or 'unset'} vs {prio or 'unset'}). They cannot "
                "be merged: the band is inherited verbatim by every article the rule admits, so "
                "picking one would be choosing the client's landscape judgement for them. Decide "
                "which band is right and make the sheet say it once, or declare "
                '"on_priority_conflict": "strongest" in the mapping to take the stronger band.')
            continue
        slugs[slug] = (n, prio, len(out))
        termsets[slug] = myterms

        # Populated columns AND together; terms inside one column OR. This is `query_builder`'s
        # contract, and the ORDER of the AND-groups is the runtime's column order rather than the
        # spreadsheet's, so two workbooks that list the same columns differently still compile to
        # the same query string.
        groups = {col: list(cells.get(col) or []) for col in _RULE_TERM_COLUMNS
                  if cells.get(col)}
        entry = {"asset": display, "company": "; ".join(companies),
                 "google_string": _google(groups), "_groups": groups}
        if prio:
            entry["priority"] = prio
        grp = cells.get("group") or []
        if grp:
            try:
                entry["group_no"] = int(str(grp[0]).strip())
            except ValueError:
                errs.append(f"{name} row {n}: group {grp[0]!r} is not a number. group_no ties the "
                            "rule to the feed's competition group of the same number.")
                continue
        out.append(entry)
    if conflicts:
        print(f"  note: {name}: {len(conflicts)} priority conflict(s) resolved to the STRONGEST "
              f"band by declared policy: {'; '.join(conflicts)}")
    if merged:
        print(f"  note: {name}: {merged} duplicate row(s) merged into the rule they duplicate "
              "— same terms and same priority, so they select the same articles. Their terms "
              "were UNIONED in, not dropped.")
    return out, errs


def compile_watchlist(name: str, rows) -> tuple[list[str], list[str]]:
    """Rows -> registry-namespaced trial IDs (``NCT:NCT01234567``)."""
    out: list[str] = []
    errs: list[str] = []
    seen: set[str] = set()
    for n, cells in rows:
        for raw in cells.get("trial_id") or []:
            tid = raw.strip()
            ns = next((reg for reg, pat in _REGISTRIES if pat.match(tid)), None)
            if ns is None:
                errs.append(
                    f"{name} row {n}: {tid!r} matches no known trial registry "
                    f"({', '.join(r for r, _ in _REGISTRIES)}). Coercing it to an NCT would store "
                    "it in an NCT-only column where it can never resolve.")
                continue
            line = f"{ns}:{tid.upper() if ns == 'NCT' else tid}"
            if line not in seen:
                seen.add(line)
                out.append(line)
    return out, errs


def compile_terms(name: str, rows, key: str) -> tuple[list[str], list[str]]:
    """Rows -> a flat vocabulary list (keyword_terms / trial_acronyms)."""
    out: list[str] = []
    errs: list[str] = []
    seen: set[str] = set()
    for n, cells in rows:
        for t in cells.get(key) or []:
            t = t.strip()
            if len(t) < 4 and t not in _SHORT_OK:
                errs.append(f"{name} row {n}: {t!r} is under the matcher's 4-character floor and "
                            "can never match. Add it to query_builder._SHORT_ACRONYMS (disease) or "
                            "_SHORT_COMPANY_ACRONYMS (organisation) if it is a "
                            "real acronym that needs contextual handling.")
                continue
            if t.lower() not in seen:
                seen.add(t.lower())
                out.append(t)
    return out, errs


# The runtime's OWN definition of "a column that can never match", imported rather than restated.
# Four different versions of this predicate had already drifted apart across the codebase; the
# authoring tool disagreeing with the matcher about what is loadable is worse than not checking.
# The literal fallback keeps this module importable without a DSN (app.query_builder pulls in
# app.config), and is deliberately conservative: it only ever refuses MORE.
try:  # pragma: no cover - exercised implicitly
    from app.query_builder import column_is_unmatchable as _unmatchable  # type: ignore
    from app.query_builder import _SHORT_ACRONYMS as _DIS  # type: ignore
    from app.query_builder import _SHORT_COMPANY_ACRONYMS as _CO  # type: ignore
    _SHORT_OK = set(_DIS) | set(_CO)
except Exception:  # noqa: BLE001
    _SHORT_OK = {"AML", "ACC", "MYB", "ALL", "CML", "CLL", "AKI", "IPF", "SLE", "BGI"}

    def _unmatchable(terms) -> bool:  # type: ignore[misc]
        real = [str(t).strip() for t in (terms or []) if str(t).strip()]
        return bool(real) and all(len(t) < 4 and t not in _SHORT_OK for t in real)


# ----------------------------------------------------------------- compile
def compile_pack(sheets: dict[str, list[list]], mapping: dict, *,
                 meta_stop: set[str] | None = None) -> tuple[dict[str, str], dict]:
    """(files to write, report). PURE — no I/O, no database, no openpyxl.

    Returns ``({}, report)`` with ``report["ok"] is False`` if anything failed closed. A partial
    pack is never returned: half a client's roster loaded successfully is worse than none of it,
    because it looks like it worked.
    """
    if meta_stop is None:
        meta_stop = _load_meta_stop()
    report: dict = {"feed_key": mapping.get("feed_key"), "sheets": [], "errors": [], "counts": {}}
    report["errors"].extend(validate_mapping(mapping, sheets))

    files: dict[str, str] = {}
    if report["errors"]:
        report["ok"] = False
        return {}, report

    rules: list[dict] = []
    watch: list[str] = []
    terms: list[str] = []
    acronyms: list[str] = []
    for decl in mapping["sheets"]:
        name, art = decl["sheet"], decl["artefact"]
        if art == "ignore":
            report["sheets"].append({"sheet": name, "artefact": "ignore", "rows": 0,
                                     "note": "declared not needed"})
            continue
        rows = _rows_of(sheets[name], decl)
        if art == "keyword_rules":
            got, errs = compile_keyword_rules(
                name, rows, meta_stop,
                on_priority_conflict=str(mapping.get("on_priority_conflict") or "refuse"))
            rules.extend(got)
        elif art == "watchlist":
            got, errs = compile_watchlist(name, rows)
            watch.extend(got)
        elif art == "keyword_terms":
            got, errs = compile_terms(name, rows, "term")
            terms.extend(got)
        elif art == "trial_acronyms":
            got, errs = compile_terms(name, rows, "trial_acronym")
            acronyms.extend(got)
        else:  # sources
            got, errs = [], [f"{name}: artefact 'sources' is not implemented in this compiler yet; "
                             "hand the CSV to the pack directly."]
        report["errors"].extend(errs)
        entry = {"sheet": name, "artefact": art, "rows": len(rows), "emitted": len(got)}
        if decl.get("_excluded_no_priority"):
            # Never silent. "Only exact High/Medium/Low rows are executable" means some client
            # rows are deliberately NOT loaded, and the caller must be able to see how many.
            entry["excluded_no_priority"] = decl["_excluded_no_priority"]
        if decl.get("row_filter"):
            entry["row_filter"] = decl["row_filter"]
        if decl.get("skip_rows"):
            # Never silent. A skipped row is data the client supplied and we chose not to load.
            entry["skipped_rows"] = list(decl["skip_rows"])
        report["sheets"].append(entry)

    if report["errors"]:
        report["ok"] = False
        return {}, report

    if rules:
        # Drop the compile-time bookkeeping. A pack artefact is a client-facing file;
        # leaking internal keys into it makes every future diff noisier for no gain.
        clean = [{k: v for k, v in r.items() if not k.startswith("_")} for r in rules]
        files["assets.json"] = json.dumps(clean, indent=1, ensure_ascii=False)
    if watch:
        files["watchlist.txt"] = "\n".join(watch) + "\n"
    if terms:
        files["keyword_terms.txt"] = "\n".join(terms) + "\n"
    if acronyms:
        files["trial_acronyms.csv"] = "trial_acronym\n" + "\n".join(acronyms) + "\n"
    report["counts"] = {"keyword_rules": len(rules), "watchlist": len(watch),
                        "keyword_terms": len(terms), "trial_acronyms": len(acronyms)}
    report["ok"] = True
    return files, report


def _load_meta_stop() -> set[str]:
    """``_META_STOP`` read from the loader's SOURCE, not re-declared.

    Parsed rather than imported because that module needs a DSN at import time. A copy of the set
    would drift, and the whole point of asserting on it is that it is the SAME set the loader
    would have silently filtered by.
    """
    import ast
    src = (Path(__file__).resolve().parent / "load_keyword_rules_from_assets.py").read_text(
        encoding="utf-8")
    for node in ast.walk(ast.parse(src)):
        if (isinstance(node, ast.Assign) and node.targets
                and getattr(node.targets[0], "id", None) == "_META_STOP"):
            return {str(v) for v in ast.literal_eval(node.value)}
    raise RuntimeError("_META_STOP not found in load_keyword_rules_from_assets.py")


# ----------------------------------------------------------------- CLI
#: Report headings, matched against an error's text. Ordered — first match wins.
_ERROR_KINDS = (
    ("PLACEHOLDER asset name — the client must say what these rows are", "is a PLACEHOLDER"),
    ("DUPLICATE asset — two rows mint the same slug", "duplicates row"),
    ("UNKNOWN trial registry", "no known trial registry"),
    ("META/COMMON word in a term — usually a shifted column", "stop set"),
    ("UNDER the matcher's 4-character floor", "4-character floor"),
    ("PRIORITY is not high/medium/low", "not high/medium/low"),
    ("MAPPING is incomplete or wrong", "artefact"),
)


def _error_kind(err: str) -> str:
    for label, needle in _ERROR_KINDS:
        if needle.lower() in err.lower():
            return label
    return "OTHER"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("workbook")
    ap.add_argument("--mapping", help="the mapping JSON a human filled in")
    ap.add_argument("--emit-mapping", action="store_true",
                    help="print a skeleton mapping for this workbook and exit. Every artefact is "
                         "null: the file is unusable until a person fills the semantics in.")
    ap.add_argument("--out", help="pack directory to write (required unless --emit-mapping)")
    ap.add_argument("--json", action="store_true", help="emit the report as JSON")
    args = ap.parse_args()

    wb_path = Path(args.workbook)
    if not wb_path.is_file():
        print(f"compile_workbook_to_pack: no such workbook: {wb_path}")
        return 2
    sheets = read_sheets(wb_path)

    if args.emit_mapping:
        print(json.dumps(emit_mapping_skeleton(sheets), indent=2, ensure_ascii=False))
        return 0

    if not args.mapping or not args.out:
        print("compile_workbook_to_pack: --mapping and --out are both required.\n"
              "Start with:  --emit-mapping > mapping.json")
        return 2

    mapping = json.loads(Path(args.mapping).read_text(encoding="utf-8"))
    files, report = compile_pack(sheets, mapping)
    report["source_workbook"] = str(wb_path)
    report["source_workbook_sha256"] = hashlib.sha256(wb_path.read_bytes()).hexdigest()

    if not report["ok"]:
        if args.json:
            print(json.dumps(report, indent=2))
        else:
            print(f"\ncompile_workbook_to_pack — REFUSED ({len(report['errors'])} problems)\n")
            # Group by the KIND of problem. A roster with thirty rows sharing one placeholder name
            # produces thirty near-identical lines, and a report that scrolls is a report nobody
            # reads to the end — which would hide the two DIFFERENT problems underneath.
            groups: dict[str, list[str]] = {}
            for e in report["errors"]:
                groups.setdefault(_error_kind(e), []).append(e)
            for kind, es in groups.items():
                print(f"  {kind}  ({len(es)})")
                for e in es[:3]:
                    print(f"    - {e}")
                if len(es) > 3:
                    rows = [m.group(0) for m in (re.search(r"row \d+", x) for x in es[3:]) if m]
                    print(f"    ... and {len(es) - 3} more: {', '.join(rows[:14])}"
                          + (" ..." if len(rows) > 14 else ""))
                print()
            print("No pack was written. Every one of these would otherwise have become a "
                  "silent drop at load time.\n")
        return 1

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    for fname, content in files.items():
        (out / fname).write_text(content, encoding="utf-8")
    manifest = [
        f"feed_key: {report['feed_key']}",
        f"pack_version: {mapping.get('pack_version', 1)}",
        f"source_workbook: {wb_path.name}",
        f"source_workbook_sha256: {report['source_workbook_sha256']}",
        "# compiled by scripts/compile_workbook_to_pack.py — see mapping for sheet semantics",
    ]
    (out / "manifest.yaml").write_text("\n".join(manifest) + "\n", encoding="utf-8")

    if args.json:
        print(json.dumps(report, indent=2))
    else:
        print(f"\ncompile_workbook_to_pack — {report['feed_key']} -> {out}\n")
        for s in report["sheets"]:
            print(f"  {s['sheet']:<28} {s['artefact']:<16} {s.get('rows', 0):>5} rows"
                  f" -> {s.get('emitted', 0)}")
        print(f"\n  wrote {len(files) + 1} files. Review, commit, then:")
        print(f"    python scripts/apply_indication_pack.py {out}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())

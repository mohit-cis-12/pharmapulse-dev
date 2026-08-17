"""The workbook compiler decides nothing and fails closed.

A client workbook is somebody else's spreadsheet. The dangerous step is not parsing it — it is the
row of judgement calls a person makes while parsing it, which afterwards leaves no trace. A sheet
of BC_HRP breast-cancer assets nearly got merged into a KRAS feed; a sheet of trial IDs nearly
became keyword rules. Neither would have looked like an error.

So the compiler's contract is structural: the sheet -> artefact -> feed mapping is DECLARED by a
person, and everything the tool cannot verify refuses the whole pack. The fixtures below pin the
refusals, because a compiler that fails open is worse than no compiler — it launders a guess into
a versioned artefact.

Every check drives the pure `compile_pack` / `validate_mapping` path with plain lists. That is
deliberate: the defects live in validation, and validation must not be reachable only through a
binary file format. It also means these run with no openpyxl and no database.

    docker compose -p pharmaci_staging run --rm --no-deps api python tests/test_workbook_compiler.py
"""
from __future__ import annotations

import json as _json
import sys

from scripts.compile_workbook_to_pack import (
    _slugify,
    compile_pack,
    emit_mapping_skeleton,
    split_cell,
    validate_mapping,
)

FAILURES: list[str] = []


def check(name: str, cond: bool, detail: str = "") -> None:
    print(f"  [{'PASS' if cond else 'FAIL'}] {name}" + (f"  ({detail})" if detail else ""))
    if not cond:
        FAILURES.append(name)


def has(errs: list[str], *needles: str) -> bool:
    return any(all(n.lower() in e.lower() for n in needles) for e in errs)


# A workbook with the 2-row banner client sheets actually carry.
SHEETS = {
    "Assets": [
        ["ACME Oncology — Asset Roster", None, None],
        ["Generated 2026-08-01", None, None],
        ["Asset", "Company", "Priority"],
        ["Osimertinib; Tagrisso", "AstraZeneca", "High"],
        ["Sotorasib; Lumakras", "Amgen", "medium"],
    ],
    "Trials": [
        ["Trial IDs", None],
        ["NCT Number", None],
        ["NCT01234567", None],
        ["2024-512345-11", None],
    ],
}


def mapping(**over) -> dict:
    m = {
        "feed_key": "TESTFEED",
        "pack_version": 1,
        "sheets": [
            {"sheet": "Assets", "artefact": "keyword_rules", "header_row": 3,
             "columns": {"asset": "Asset", "company": "Company", "priority": "Priority"}},
            {"sheet": "Trials", "artefact": "watchlist", "header_row": 2,
             "columns": {"trial_id": "NCT Number"}},
        ],
    }
    m.update(over)
    return m


def main() -> int:
    print("-- the happy path compiles --")
    files, rep = compile_pack(SHEETS, mapping())
    check("a fully declared workbook compiles", rep["ok"], str(rep["errors"])[:120])
    check("it emits assets.json", "assets.json" in files)
    check("it emits watchlist.txt", "watchlist.txt" in files)
    check("';' inside a cell is OR", split_cell("A; B ;C") == ["A", "B", "C"])
    check("both rows became rules", rep["counts"]["keyword_rules"] == 2)
    emitted = _json.loads(files["assets.json"])
    check("populated columns AND together",
          emitted[0]["google_string"] == '("Osimertinib" OR "Tagrisso") AND ("AstraZeneca")',
          emitted[0]["google_string"])
    check("priority is carried VERBATIM, only case-normalised",
          [e.get("priority") for e in emitted] == ["high", "medium"],
          "priority is the client's judgement, never inferred")

    print("\n-- it decides NOTHING: the mapping must say what each sheet is --")
    m = mapping()
    m["sheets"][0]["artefact"] = None
    check("artefact: null refuses", has(validate_mapping(m, SHEETS), "a human must say"))
    m = mapping()
    m["feed_key"] = None
    check("a mapping with no feed_key refuses",
          has(validate_mapping(m, SHEETS), "which feed"),
          "the question that must never be answered by inference")
    m = mapping()
    m["feed_key"] = "9bad"
    check("an invalid feed_key refuses", has(validate_mapping(m, SHEETS), "not a valid registry"))
    m = mapping()
    m["sheets"] = m["sheets"][:1]
    check("an UNDECLARED sheet refuses — silence about a sheet is never allowed",
          has(validate_mapping(m, SHEETS), "Trials", "not declared"))
    m = mapping()
    m["sheets"][0]["artefact"] = "keyword_rulez"
    check("an unrecognised artefact refuses rather than falling through to ignore",
          has(validate_mapping(m, SHEETS), "unknown artefact"))

    print("\n-- the banner trap: header_row is explicit, never sniffed --")
    m = mapping()
    del m["sheets"][0]["header_row"]
    check("a missing header_row refuses", has(validate_mapping(m, SHEETS), "explicit integer"))
    m = mapping()
    m["sheets"][0]["header_row"] = 1          # the banner
    check("pointing header_row at the banner refuses (columns are not there)",
          has(validate_mapping(m, SHEETS), "not in header row"),
          "reading the banner is how every column name comes out wrong at once")

    print("\n-- the shifted-column trap --")
    m = mapping()
    m["sheets"][0]["columns"]["asset"] = "Assets"      # off by one letter
    errs = validate_mapping(m, SHEETS)
    check("a column not in the header refuses", has(errs, "not in header row"))
    check("the refusal SHOWS the headers it did find", has(errs, "found:"),
          "an error you cannot act on is a stack trace")

    shifted = {**SHEETS, "Assets": [
        SHEETS["Assets"][0], SHEETS["Assets"][1], ["Asset", "Company", "Priority"],
        ["High", "Yes", "High"],                       # a whole row shifted one column left
    ]}
    _f, rep = compile_pack(shifted, mapping())
    check("a shifted row whose terms are meta words FAILS the pack",
          not rep["ok"] and has(rep["errors"], "stop set"),
          "the loader filters these silently; at 1,611 rules a silent drop is invisible")
    check("the meta-word refusal names the sheet and row",
          has(rep["errors"], "assets row 4"))

    print("\n-- the loader's other silent drops become errors --")
    # This case USED to expect a refusal, on the old model where any slug collision was a
    # conflict. That was wrong: AstraZeneca's osimertinib and Merck's osimertinib are two
    # different client rules that merely share a drug name, and refusing the pack — or worse,
    # merging them — loses one of them. A collision is only a conflict when the DISCRIMINATING
    # dimensions (company / indication / trial) agree; otherwise the rows are disambiguated.
    dupe = {**SHEETS, "Assets": SHEETS["Assets"] + [["Osimertinib", "Merck", "low"]]}
    files, rep = compile_pack(dupe, mapping())
    check("same drug, different company -> TWO rules, not a refusal and not a merge",
          rep["ok"] and rep["counts"]["keyword_rules"] == 3, str(rep.get("counts")))
    if rep["ok"]:
        got = _json.loads(files["assets.json"])
        osi = [e for e in got if "Osimertinib" in e["google_string"]]
        check("each keeps its own company and band",
              sorted((e["company"], e["priority"]) for e in osi)
              == [("AstraZeneca", "high"), ("Merck", "low")], str(osi))
    short = {**SHEETS, "Assets": SHEETS["Assets"][:3] + [["XYZ", "Pfizer", "high"]]}
    _f, rep = compile_pack(short, mapping())
    check("a term under the matcher's 4-char floor FAILS the pack",
          not rep["ok"] and has(rep["errors"], "4-character floor"),
          "a rule built on it would look configured and match nothing")
    known = {**SHEETS, "Assets": SHEETS["Assets"][:3] + [["AML", "Pfizer", "high"]]}
    _f, rep = compile_pack(known, mapping())
    check("a SHORT ACRONYM the matcher already handles is allowed through", rep["ok"],
          "AML/ACC/MYB are in query_builder._SHORT_ACRONYMS — that problem is already solved")

    print("\n-- a PLACEHOLDER asset row is KEYED ON THE COMPANY, not dropped --")
    # 40 rows of the first real workbook read "Name undisclosed". They all mint one slug from one
    # literal string, so the loader keeps the first and silently skips 39. Owner's decision
    # (2026-08-17): keep the row, key it on the company, carry indication and priority through.
    held = {**SHEETS, "Assets": SHEETS["Assets"][:3] + [
        ["Name undisclosed", "Revolution Medicines", "high"],
        ["Name undisclosed", "Mirati", "low"],
    ]}
    files, rep = compile_pack(held, mapping())
    check("placeholder rows compile instead of failing the pack", rep["ok"],
          str(rep["errors"])[:140])
    if rep["ok"]:
        got = _json.loads(files["assets.json"])
        names = [e["asset"] for e in got]
        # [:3] is the two banner rows plus the header, so the sheet has exactly the 2 rows added.
        check("each undisclosed row survives as its OWN rule", len(got) == 2,
              f"{len(got)} rules from 2 rows")
        check("two undisclosed rows do NOT collapse into one",
              len({e["asset"] for e in got if "undisclosed" in e["asset"]}) == 2, str(names))
        rm = next((e for e in got if "Revolution" in e["asset"]), None)
        check("the row is keyed on the company", rm is not None and "Revolution Medicines"
              in rm["asset"], str(rm))
        check("the PRIORITY from the sheet is carried through unchanged",
              rm is not None and rm.get("priority") == "high",
              "priority is the client's landscape judgement")
        check("the placeholder text never becomes a match term",
              all("undisclosed" not in e["google_string"].lower() for e in got),
              "otherwise the rule matches the literal words 'name undisclosed' in article text")
        check("the company IS a match term", rm is not None
              and '"Revolution Medicines"' in rm["google_string"], str(rm))
    noco = {**SHEETS, "Assets": SHEETS["Assets"][:3] + [["Name undisclosed", "", "high"]]}
    _f, rep = compile_pack(noco, mapping())
    check("a placeholder with NO company still fails — the row has no identity at all",
          not rep["ok"] and has(rep["errors"], "no company to key the rule on"))

    print("\n-- an unknown logical column is refused, not ignored --")
    m = mapping()
    m["sheets"][0]["columns"]["moa"] = "Priority"
    check("a column name the artefact does not understand refuses",
          has(validate_mapping(m, SHEETS), "not a column", "understands"),
          "it would be read out of the sheet and then dropped")
    m = mapping()
    m["sheets"][1]["columns"] = {"asset": "NCT Number"}
    check("a keyword_rules column on a watchlist sheet refuses",
          has(validate_mapping(m, SHEETS), "not a column"))

    print("\n-- the runtime's FULL term-column set is supported, not just asset/company --")
    wide = {"Wide": [
        ["Asset", "Indication", "Trial Acronym", "Company", "Priority", "Group"],
        ["Palbociclib", "breast cancer", "PALOMA-2", "Pfizer", "high", "1"],
    ]}
    wm = {"feed_key": "TESTFEED", "sheets": [{
        "sheet": "Wide", "artefact": "keyword_rules", "header_row": 1,
        "columns": {"asset": "Asset", "indication": "Indication",
                    "trial_acronym": "Trial Acronym", "company": "Company",
                    "priority": "Priority", "group": "Group"}}]}
    files, rep = compile_pack(wide, wm)
    check("indication and trial_acronym columns compile", rep["ok"], str(rep["errors"])[:120])
    if rep["ok"]:
        e = _json.loads(files["assets.json"])[0]
        check("every populated column becomes an AND group",
              e["google_string"] == '("Palbociclib") AND ("breast cancer") AND ("Pfizer") '
                                    'AND ("PALOMA-2")',
              e["google_string"])
        check("group compiles to group_no", e.get("group_no") == 1,
              "group_no ties the rule to the feed's competition group of the same number")
    bad_g = {"Wide": wide["Wide"][:1] + [
        ["Palbociclib", "breast cancer", "PALOMA-2", "Pfizer", "high", "one"]]}
    _f, rep = compile_pack(bad_g, wm)
    check("a non-numeric group FAILS rather than defaulting to 1",
          not rep["ok"] and has(rep["errors"], "is not a number"))

    print("\n-- the floor kills a COLUMN, not a term --")
    # `_term_hits` is an any() over a column, so a short token beside a long one is harmless.
    # Checking per-term instead refused two good rows of the first real workbook:
    # 'BMS-986523;BMS986523;BMS 986523' (because COMPANY read 'Bristol Myers Squibb;BMS') and
    # 'GD-2;GD2;GD 2;GD-4;GD4;GD 4' (because three of six spellings are 3 characters).
    mixed = {**SHEETS, "Assets": SHEETS["Assets"][:3] + [
        ["BMS-986523; BMS986523; BMS 986523", "Bristol Myers Squibb; BMS", "high"]]}
    _f, rep = compile_pack(mixed, mapping())
    check("a short term BESIDE a long one in the same column is fine", rep["ok"],
          str(rep["errors"])[:150])
    allshort = {**SHEETS, "Assets": SHEETS["Assets"][:3] + [["Palbociclib", "BMS", "high"]]}
    _f, rep = compile_pack(allshort, mapping())
    check("a column whose EVERY term is short still fails the pack",
          not rep["ok"] and has(rep["errors"], "no term at or above"),
          "columns AND together, so one dead column makes the whole rule inert")

    print("\n-- a duplicate MERGES when nothing behavioural differs, REFUSES when it does --")
    # TNG260 appeared at rows 78 and 95 of the real workbook as
    # 'TNG260;TNG 260;TNG-260' vs 'TNG260;TNG-260;TNG 260' — same terms, different order. `;` is
    # OR, so order carries no meaning: one rule typed twice.
    reorder = {**SHEETS, "Assets": SHEETS["Assets"][:3] + [
        ["TNG260; TNG 260; TNG-260", "Tango Therapeutics", "high"],
        ["TNG260; TNG-260; TNG 260", "Tango Therapeutics", "high"]]}
    files, rep = compile_pack(reorder, mapping())
    check("a re-ordered duplicate at the same priority merges instead of failing", rep["ok"],
          str(rep["errors"])[:140])
    if rep["ok"]:
        check("it collapses to ONE rule", len(_json.loads(files["assets.json"])) == 1)
    # AN4035 at rows 10 and 171 — same asset and company, 'high' vs 'Medium'.
    conflict = {**SHEETS, "Assets": SHEETS["Assets"][:3] + [
        ["AN4035; AN 4035", "Adlai Nortye", "high"],
        ["AN4035; AN-4035", "Adlai Nortye", "medium"]]}
    _f, rep = compile_pack(conflict, mapping())
    check("a duplicate at a DIFFERENT priority is refused",
          not rep["ok"] and has(rep["errors"], "disagree on PRIORITY"))
    check("the refusal names BOTH bands so the analyst can decide",
          has(rep["errors"], "high vs medium"),
          "the band is inherited verbatim; picking one would choose their judgement for them")
    # A duplicate must UNION, not drop: row 10 carried a trial ID row 171 lacked.
    union = {**SHEETS, "Assets": SHEETS["Assets"][:3] + [
        ["Sotorasib", "Amgen", "high"],
        ["Sotorasib; AMG-510", "Amgen", "high"]]}
    files, rep = compile_pack(union, mapping())
    if rep["ok"]:
        gs = _json.loads(files["assets.json"])[0]["google_string"]
        check("merging UNIONS the terms rather than dropping the second row",
              "AMG-510" in gs, gs)
    check("no compile-time bookkeeping leaks into the artefact",
          rep["ok"] and all(not k.startswith("_") for k in _json.loads(files["assets.json"])[0]))

    print("\n-- PROSE is not a term --")
    # Row 2 of the first real workbook held a 4,787-character "MOA Key words: ..." instructions
    # block in the INDICATION column — a note parked BELOW the header, where no banner heuristic
    # can see it. It compiled into a keyword rule whose match string was the whole essay.
    prose = {**SHEETS, "Assets": SHEETS["Assets"][:3] + [
        ["Palbociclib", "P" * 400, "high"]]}
    _f, rep = compile_pack(prose, mapping())
    check("a cell of prose in a data row FAILS the pack",
          not rep["ok"] and has(rep["errors"], "that is prose, not a term"))
    check("the refusal says WHERE to fix it", has(rep["errors"], "header_row"),
          "an error you cannot act on is a stack trace")

    print("\n-- a skipped row is DECLARED and REPORTED, never silent --")
    m = mapping()
    m["sheets"][0]["skip_rows"] = [4]
    files, rep = compile_pack(SHEETS, m)
    check("a declared skip_rows drops exactly that row", rep["ok"]
          and rep["counts"]["keyword_rules"] == 1, str(rep["counts"]))
    check("the report SAYS which rows were skipped",
          any(s.get("skipped_rows") == [4] for s in rep["sheets"]),
          "a skipped row is data the client supplied and we chose not to load")

    print("\n-- a priority conflict is refused BY DEFAULT, resolved only when DECLARED --")
    conflict2 = {**SHEETS, "Assets": SHEETS["Assets"][:3] + [
        ["AN4035", "Adlai Nortye", "medium"],
        ["AN4035", "Adlai Nortye", "high"]]}
    _f, rep = compile_pack(conflict2, mapping())
    check("default is still REFUSE", not rep["ok"] and has(rep["errors"], "disagree on PRIORITY"))
    check("the refusal names the escape hatch", has(rep["errors"], "on_priority_conflict"))
    m2 = mapping()
    m2["on_priority_conflict"] = "strongest"
    files, rep = compile_pack(conflict2, m2)
    check("a DECLARED policy resolves it", rep["ok"], str(rep["errors"])[:120])
    if rep["ok"]:
        e = _json.loads(files["assets.json"])[0]
        check("it takes the STRONGER band", e.get("priority") == "high", str(e))

    print("\n-- two rows that DIFFER must never merge, however alike they look --")
    # Both from the Remix AML sheet, and both nearly cost a client rule:
    #   rows 220/222 — same asset name "CD123/CD33 CART cells", DIFFERENT companies
    #                  (Chongqing Precision Biotech vs Essen Biotech)
    #   rows 35/77   — same company AbbVie, DIFFERENT trials, and DIFFERENT priorities
    # The old merge test was "same priority", which deleted the first pair outright and, for the
    # second, manufactured 15 false conflicts that a "strongest band" policy would have resolved by
    # promoting Low to High — the one thing the client spec forbids absolutely.
    same_asset = {"Assets": [["Asset", "Company", "Priority"],
                             ["CD123/CD33 CART cells", "Chongqing Precision Biotech", "medium"],
                             ["CD123/CD33 CART cells", "Essen Biotech", "medium"]]}
    m = mapping()
    m["sheets"] = [{"sheet": "Assets", "artefact": "keyword_rules", "header_row": 1,
                    "columns": {"asset": "Asset", "company": "Company", "priority": "Priority"}}]
    files, rep = compile_pack(same_asset, m)
    check("same asset + different company stays TWO rules", rep["ok"]
          and rep["counts"]["keyword_rules"] == 2, str(rep.get("counts")))
    if rep["ok"]:
        got = _json.loads(files["assets.json"])
        check("and the two carry different companies",
              {e["company"] for e in got} == {"Chongqing Precision Biotech", "Essen Biotech"})

    diff_trials = {"Assets": [["Asset", "Trial", "Company", "Priority"],
                              ["", "NCT04086264;NCT03386513", "AbbVie", "high"],
                              ["", "NCT06068868", "AbbVie", "low"]]}
    m2 = mapping()
    m2["sheets"] = [{"sheet": "Assets", "artefact": "keyword_rules", "header_row": 1,
                     "columns": {"trial_id": "Trial", "company": "Company", "priority": "Priority"}}]
    files, rep = compile_pack(diff_trials, m2)
    check("no asset column: rows are keyed on their TRIALS, not their company",
          rep["ok"] and rep["counts"]["keyword_rules"] == 2, str(rep.get("counts")))
    check("so a high row and a low row for one company do NOT collide", rep["ok"],
          "collapsing them would promote Low to High — forbidden by the client spec")
    if rep["ok"]:
        got = _json.loads(files["assets.json"])
        check("each keeps its own client band",
              sorted(e["priority"] for e in got) == ["high", "low"], str(got))

    print("\n-- priority is never guessed --")
    badp = {**SHEETS, "Assets": SHEETS["Assets"][:3] + [["Palbociclib", "Pfizer", "Hgih"]]}
    _f, rep = compile_pack(badp, mapping())
    check("an unrecognised priority FAILS rather than defaulting to medium",
          not rep["ok"] and has(rep["errors"], "not high/medium/low"),
          "the article inherits this value verbatim as its band")

    print("\n-- trial IDs are registry-namespaced, never coerced --")
    files, rep = compile_pack(SHEETS, mapping())
    wl = files["watchlist.txt"].split()
    check("an NCT is namespaced NCT:", "NCT:NCT01234567" in wl)
    check("an EU CTIS number is namespaced CTIS:, not stored as an NCT",
          "CTIS:2024-512345-11" in wl,
          "landscape_trials.nct_id is NCT-only; a coerced CTIS number never resolves")
    junk = {**SHEETS, "Trials": SHEETS["Trials"][:2] + [["not-a-trial-id", None]]}
    _f, rep = compile_pack(junk, mapping())
    check("an ID matching no registry FAILS the pack",
          not rep["ok"] and has(rep["errors"], "no known trial registry"))

    print("\n-- a refusal writes NOTHING: no partial packs --")
    files, rep = compile_pack(badp, mapping())
    check("a failed compile returns zero files", files == {},
          "half a client's roster loaded is worse than none — it looks like it worked")

    print("\n-- the emitted skeleton is unusable until a human edits it --")
    sk = emit_mapping_skeleton(SHEETS)
    check("the skeleton leaves feed_key null", sk["feed_key"] is None)
    check("the skeleton leaves every artefact null",
          all(s["artefact"] is None for s in sk["sheets"]))
    check("it round-trips the real sheet names",
          [s["sheet"] for s in sk["sheets"]] == list(SHEETS))
    check("it PROPOSES the header row past the banner",
          next(s for s in sk["sheets"] if s["sheet"] == "Assets")["header_row"] == 3)
    check("it shows the banner rows it proposes to skip, rather than hiding the heuristic",
          len(next(s for s in sk["sheets"] if s["sheet"] == "Assets")["_banner_preview"]) == 2)
    check("the skeleton itself is refused if used unedited",
          bool(validate_mapping(sk, SHEETS)))

    print("\n-- the compiler's slug is BYTE-IDENTICAL to the loader's --")
    import ast
    import re as _re
    from pathlib import Path
    src = (Path(__file__).resolve().parent.parent
           / "scripts/load_keyword_rules_from_assets.py").read_text(encoding="utf-8")
    fn = next(n for n in ast.walk(ast.parse(src))
              if isinstance(n, ast.FunctionDef) and n.name == "_slugify")
    ns: dict = {"re": _re, "hashlib": __import__("hashlib")}
    exec(compile(ast.Module(body=[fn], type_ignores=[]), "<loader>", "exec"), ns)
    loader_slugify = ns["_slugify"]
    same = all(_slugify(t) == loader_slugify(t) for t in
               ("Osimertinib", "AZD-9291 / Tagrisso", "", "Ærø-1", "x" * 80))
    check("both minters produce the same slug for the same asset name", same,
          "the pack owns its rows BY slug — a divergence loses ownership on first load")

    print(f"\n{'FAILED: ' + '; '.join(FAILURES) if FAILURES else 'the compiler decides nothing and fails closed'}")
    return 1 if FAILURES else 0


if __name__ == "__main__":
    sys.exit(main())

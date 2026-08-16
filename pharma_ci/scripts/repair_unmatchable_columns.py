"""Repair keyword rules with a column that can NEVER match, by learning the right spelling.

`query_builder._term_hits` skips any term under 4 characters — even word-bounded, short tokens
collide far too often ("OCA" inside "Montes de Oca", "AUD" inside "AUDio"). That floor is correct
and stays.

The failure it creates is silent and total. Columns AND together, so a rule whose ENTIRE company
column is `["BMS"]` can never satisfy that column, and therefore the whole rule matches nothing —
no error, no warning, and the rule still shows in Manage Keywords looking perfectly configured.
Measured on staging 2026-08-16: four such rules, and **two of them are HIGH priority** — KRAS's
flagship row (21 KRAS asset terms AND `BMS`) and SCZ's Cobenfy row had never matched an article.

**The fix is data, not code.** The same database already spells these companies correctly in other
rules — `["BMS", "Bristol-Myers Squibb", "BMY"]` in ACC and AML, `["National Cancer Institute
(NCI)"]` in ES_SCLC. The broken rows are simply the ones where only the abbreviation survived. So
this script LEARNS each expansion from the analyst's own rules rather than inventing company names:
it scans every rule for a column that pairs the short token with longer spellings, and reuses
exactly those. Nothing is invented; a token with no evidence anywhere is reported, not guessed.

That keeps the analyst's intent intact. Adding the long form does not widen the rule — the column
still means "this company" — it just becomes expressible. Dropping the dead column instead WOULD
widen it (`KRAS-terms AND BMS` becoming `KRAS-terms`), silently promoting a scoped row into a
catch-all, which is the opposite of what the analyst wrote.

    python scripts/repair_unmatchable_columns.py                 # dry run (default)
    python scripts/repair_unmatchable_columns.py --apply
    python scripts/repair_unmatchable_columns.py --feed KRAS --apply

Idempotent: a rule already carrying a long spelling is not a candidate, so re-running changes
nothing. Prevention lives elsewhere and is already in place — `compile_workbook_to_pack.py` fails
the pack on a sub-4-char term, and `verify_indication.py` reports these rules per feed.
"""
from __future__ import annotations

import argparse
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import text  # noqa: E402

from app.database import SessionLocal  # noqa: E402
from app.query_builder import column_is_unmatchable  # noqa: E402

_MIN = 4


def _real(vals) -> list[str]:
    return [str(v).strip() for v in (vals or []) if str(v).strip()]


def _is_dead(vals: list[str]) -> bool:
    """Delegates to query_builder.column_is_unmatchable — the runtime's own definition.

    Restating the predicate here is how this script came to disagree with the matcher about
    ["BGI"] after the matcher started accepting it."""
    return column_is_unmatchable(vals)


#: Corporate-form words that carry no acronym letter. "Bristol-Myers Squibb Inc" is still BMS.
_NOISE_WORDS = {"inc", "inc.", "ltd", "ltd.", "llc", "plc", "co", "co.", "corp", "corp.",
                "sa", "ag", "nv", "as", "ab", "oy", "kk", "gmbh", "spa", "pharma",
                "pharmaceuticals", "pharmaceutical", "therapeutics", "biosciences",
                "sciences", "the", "and", "of", "for"}


def _initials(long_form: str) -> str:
    """The acronym a long name would produce. 'Bristol-Myers Squibb' -> 'BMS'."""
    import re as _re
    words = [w for w in _re.split(r"[^A-Za-z0-9]+", long_form) if w]
    keep = [w for w in words if w.lower() not in _NOISE_WORDS]
    return "".join(w[0].upper() for w in (keep or words))


def learn_expansions(rows) -> dict[str, list[str]]:
    """short token -> longer spellings, accepted only on EVIDENCE THAT THEY ARE THE SAME ENTITY.

    An earlier version of this learned by co-occurrence: any long term sharing a cell with a short
    one. The dry run immediately showed why that is wrong — BC_HRP has a PARTNERSHIP row reading
    `["Sichuan Baili", "BMS", "Bristol Myers Squibb", "SystImmune"]`, so co-occurrence proposed
    adding "Sichuan Baili" and "SystImmune" to KRAS's BMS rule. That would have made a
    BMS-scoped rule fire on unrelated Sichuan Baili news — WIDENING it, the exact failure this
    script argues against when it refuses to simply drop the dead column.

    Two evidence rules replace it, both checkable rather than statistical:

    1. **Parenthetical** — a term containing "(ABC)" declares its own abbreviation. "National
       Cancer Institute (NCI)" is unambiguous evidence for NCI, and it needs no second rule.
    2. **Initials** — the long form's significant-word initials spell the token, ignoring
       corporate-form noise. "Bristol-Myers Squibb" -> BMS. "Sichuan Baili" -> SB, so it is
       rejected for BMS no matter how often the two appear together.

    Both spellings of a genuine match are kept: "Bristol-Myers Squibb" and "Bristol Myers Squibb"
    differ only by a hyphen and the press uses both, so keeping both is recall, not noise.
    """
    import re as _re
    seen: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    longs_all: set[str] = set()
    for _fk, _slug, terms in rows:
        if not isinstance(terms, dict):
            continue
        for _col, vals in terms.items():
            for v in _real(vals):
                if len(v) >= _MIN:
                    longs_all.add(v)

    for lg in longs_all:
        # 1. self-declared: "... (NCI)"
        for m in _re.finditer(r"\(([A-Za-z0-9]{2,6})\)", lg):
            tok = m.group(1)
            bare = _re.sub(r"\s*\([^)]*\)\s*", " ", lg).strip()
            seen[tok][lg] += 2
            if bare and len(bare) >= _MIN:
                seen[tok][bare] += 2
        # 2. initials
        ini = _initials(lg)
        if 2 <= len(ini) <= 6:
            seen[ini][lg] += 1

    return {s: [lg for lg, _n in sorted(d.items(), key=lambda x: (-x[1], x[0]))]
            for s, d in seen.items()}


def plan(db, feed: str | None) -> tuple[list[dict], dict[str, list[str]]]:
    q = "SELECT feed_key, slug, terms FROM keyword_rules"
    params: dict = {}
    if feed:
        q += " WHERE feed_key = :f"
        params["f"] = feed
    rows = db.execute(text(q), params).all()
    all_rows = db.execute(text("SELECT feed_key, slug, terms FROM keyword_rules")).all()
    expansions = learn_expansions(all_rows)

    out: list[dict] = []
    for fk, slug, terms in rows:
        if not isinstance(terms, dict):
            continue
        for col, vals in terms.items():
            real = _real(vals)
            if not _is_dead(real):
                continue
            add: list[str] = []
            missing: list[str] = []
            for tok in real:
                exp = expansions.get(tok) or []
                if exp:
                    add.extend(e for e in exp if e not in add)
                else:
                    missing.append(tok)
            out.append({
                "feed_key": fk, "slug": slug, "column": col,
                "current": real, "add": add, "no_evidence": missing,
                "fixable": bool(add),
            })
    return out, expansions


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--feed", help="limit to one feed key")
    ap.add_argument("--apply", action="store_true", help="write. Omit for a dry run (default).")
    args = ap.parse_args()

    with SessionLocal() as db:
        cands, expansions = plan(db, args.feed.upper() if args.feed else None)

        if not cands:
            print("\nrepair_unmatchable_columns: no rule has an unmatchable column. Nothing to do.\n")
            return 0

        print(f"\nrepair_unmatchable_columns — {len(cands)} unmatchable column(s)"
              f"   [{'APPLY' if args.apply else 'DRY RUN — nothing written'}]\n")
        for c in cands:
            mark = "fix " if c["fixable"] else "STUCK"
            print(f"  [{mark}] {c['feed_key']:<10} {c['column']:<9} {c['current']}")
            print(f"           slug={c['slug']}")
            if c["add"]:
                print(f"           + {c['add']}   (learned from other rules in this database)")
            if c["no_evidence"]:
                print(f"           ! no expansion found anywhere for {c['no_evidence']} — this one "
                      "needs a human to supply the full name; it is NOT guessed here")
            print()

        if not args.apply:
            print("  Re-run with --apply to write.\n")
            return 0

        n = 0
        for c in cands:
            if not c["fixable"]:
                continue
            row = db.execute(text("SELECT terms FROM keyword_rules WHERE slug=:s AND feed_key=:f"),
                             {"s": c["slug"], "f": c["feed_key"]}).scalar()
            if not isinstance(row, dict):
                continue
            vals = _real(row.get(c["column"]))
            merged = vals + [a for a in c["add"] if a not in vals]
            if merged == vals:
                continue
            new_terms = dict(row)
            new_terms[c["column"]] = merged
            db.execute(text("UPDATE keyword_rules SET terms = cast(:t as jsonb) "
                            "WHERE slug=:s AND feed_key=:f"),
                       {"t": __import__("json").dumps(new_terms), "s": c["slug"],
                        "f": c["feed_key"]})
            n += 1
            print(f"  updated {c['feed_key']} {c['slug']} {c['column']} -> {merged}")
        db.commit()

        # The matcher reads a registry-versioned cache; without this the repaired rules keep
        # matching nothing until the 30s TTL lapses across every process.
        from app.indications import bump_registry_version
        bump_registry_version()
        print(f"\n  {n} rule(s) repaired; registry version bumped so the matcher reloads.\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())

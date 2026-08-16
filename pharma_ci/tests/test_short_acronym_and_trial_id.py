"""Three-character feed names, and `trial_id` as a topical signal.

Both defects were found by an external audit of the platform and verified against this branch.
Both are the same shape: a rule an analyst can create through the UI, which the system accepts,
lists, and then never matches — with no error anywhere.

**`trial_id` was not a topical column.** `src/news/KeywordsPage.tsx` defines
``TAB_COLUMNS.trial_id = ['trial_id', 'other']``, so the "Trial ID" tab writes a ``trial_id``
column. `strict_topic_match` only recognised ``indication`` / ``trial_acronym`` / ``asset``, so
every rule built on that tab failed the topical test and was inert. A registry identifier is the
most specific topical signal that exists — it names exactly one trial and cannot collide.

**AML, ACC and MYB are each 3 characters.** ``_term_hits`` skips anything under four, so the
three feeds named after those acronyms could not match their own names. The fix is not to remove
the floor — it exists because short tokens collide (``acc`` inside "account"). Instead a small
allowlist of ALL-CAPS disease/target acronyms matches CASE-SENSITIVELY, and counts as a topical
signal only when ANOTHER populated column also matched, so the row's own AND supplies the context
the acronym cannot. "AML" alone stays refused; "AML AND Kura Oncology" qualifies.

    docker compose -p pharmaci_staging run --rm --no-deps api \
        python tests/test_short_acronym_and_trial_id.py
"""
from __future__ import annotations

import sys

from app.query_builder import _locale_params, _short_token_hits, match_entry_to_rules

FAILURES: list[str] = []


def check(name: str, cond: bool, detail: str = "") -> None:
    print(f"  [{'PASS' if cond else 'FAIL'}] {name}" + (f"  ({detail})" if detail else ""))
    if not cond:
        FAILURES.append(name)


class _Rule:
    def __init__(self, terms, priority="high", rid="r1"):
        self.terms, self.priority, self.id = terms, priority, rid


def matches(text: str, terms: dict) -> bool:
    return match_entry_to_rules(text, [_Rule(terms)]) is not None


def main() -> int:
    print("-- trial_id is a topical column --")
    check("an NCT id alone qualifies a rule",
          matches("Results from NCT06500676 were reported today", {"trial_id": ["NCT06500676"]}),
          "the Trial ID tab was producing inert rules")
    check("a non-NCT registry id works the same",
          matches("Per ACTRN12620000001234 the trial completed",
                  {"trial_id": ["ACTRN12620000001234"]}))
    check("trial_id + company still ANDs",
          not matches("NCT06500676 reported", {"trial_id": ["NCT06500676"],
                                               "company": ["Genentech"]}),
          "company absent from the text, so the AND must fail")

    print("\n-- short ALL-CAPS acronyms match case-sensitively --")
    check("AML in a headline hits", _short_token_hits("New data in AML patients", ["AML"]))
    check("ACC in a headline hits", _short_token_hits("ACC 2026 abstract", ["ACC"]))
    check("MYB in a headline hits", _short_token_hits("MYB fusion identified", ["MYB"]))
    check("lowercase 'account' does NOT hit ACC",
          not _short_token_hits("the account was settled", ["ACC"]),
          "the collision the 4-char floor exists to prevent")
    check("'Acc.' capitalised differently does NOT hit",
          not _short_token_hits("Acc. to the report", ["ACC"]))
    check("an arbitrary short term is still refused",
          not _short_token_hits("the XQV deal closed", ["XQV"]),
          "only the curated acronym allowlist is exempt, not every short token")

    # A COMPANY abbreviation may join the allowlist, but only where no expansion is knowable.
    # This example used to be "BMS" — BMS is now repaired in the DATA instead
    # (repair_unmatchable_columns learns "Bristol-Myers Squibb" from the analysts' own rules),
    # which is strictly more precise than an allowlist entry and is why BMS is NOT in the set.
    # BGI is the one case where the roster only ever says "BGI" and no expansion exists anywhere,
    # so inventing a company name would be the worse option.
    check("a curated COMPANY acronym hits, case-sensitively",
          _short_token_hits("BGI reports data at ASH", ["BGI"]))
    check("lowercase inside a word does NOT hit it",
          not _short_token_hits("the bgimodel algorithm", ["BGI"]),
          "case-sensitivity + word bounds are what make a 3-letter token safe")
    check("BMS is NOT on the allowlist — it is fixed in the data instead",
          not _short_token_hits("the BMS deal closed", ["BMS"]),
          "the full legal name matches precisely; an abbreviation is a blunt instrument")

    print("\n-- a short acronym is topical only WITH other matched context --")
    check("AML + company qualifies",
          matches("Kura Oncology reports AML data",
                  {"indication": ["AML"], "company": ["Kura Oncology"]}))
    check("asset + AML qualifies",
          matches("Ziftomenib data in AML",
                  {"asset": ["Ziftomenib"], "indication": ["AML"]}))
    check("MYB + context qualifies",
          matches("MYB fusion in adenoid cystic carcinoma",
                  {"indication": ["MYB"], "other": ["adenoid cystic"]}))
    check("AML ALONE is refused",
          not matches("Something vague about AML", {"indication": ["AML"]}),
          "a bare acronym must not qualify an article on its own")
    check("'account' + a company is still refused",
          not matches("the account was settled by Acme today",
                      {"indication": ["ACC"], "company": ["Acme"]}),
          "case-sensitivity holds even when other columns match")

    print("\n-- regressions: ordinary rules are untouched --")
    check("asset + company still matches",
          matches("Kisqali data from Novartis",
                  {"asset": ["Kisqali"], "company": ["Novartis"]}))
    check("company alone is still refused",
          not matches("Roche said today", {"company": ["Roche"]}),
          "strict_topic_match")
    check("a term under 4 chars that is NOT an allowed acronym still cannot qualify",
          not matches("GD2 targeting explored", {"asset": ["GD2"]}))

    print("\n-- Google locale is configurable, and defaults to today's behaviour --")
    check("no configuration -> exactly one en-US locale",
          _locale_params("BC_HRP") == ["hl=en-US&gl=US&ceid=US:en"],
          "an empty setting must not change the sweep size")

    print(f"\n{'FAILED: ' + '; '.join(FAILURES) if FAILURES else 'all checks passed'}")
    return 1 if FAILURES else 0


if __name__ == "__main__":
    sys.exit(main())

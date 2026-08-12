"""Priority is inherited VERBATIM from the analyst keyword row that matched.

The band used to be a weight-sum over `priority_rule_weights`, floored by the user's keyword
priority — and that floor silently demoted a configured HIGH to MEDIUM, so a row an analyst had
marked high could never on its own produce a high card. That is gone. The row decides, full stop.

The load-bearing gates here:
* a HIGH row yields HIGH (the demotion is really dead — this is the whole point of the change);
* two rows matching in one feed yield the STRONGER one, which falls out of the existing
  high→medium→low sort in `keyword_rules.rules_by_feed` rather than a new tie-break;
* the fallback ladder is total — an article no row claimed still gets a band, so no card can
  render with an empty status row now that the materiality badge is going away;
* an unparseable band on the row does not leak through as None.

    docker compose -p pharmaci_staging run --rm --no-deps api python tests/test_priority_from_keyword_row.py
"""
from __future__ import annotations

import sys

from app.keyword_rules import band_rank
from app.models.enrichment import Priority
from app.query_builder import match_entry_to_all_feeds
from workers.enrich_tasks import _DEFAULT_PRIORITY, _band_for_article

FAILURES: list[str] = []


def check(name: str, cond: bool, detail: str = "") -> None:
    print(f"  [{'PASS' if cond else 'FAIL'}] {name}" + (f"  ({detail})" if detail else ""))
    if not cond:
        FAILURES.append(name)


class _Rule:
    """Duck-typed like the SimpleNamespace rows `rules_by_feed` rehydrates."""

    def __init__(self, priority, terms=None, rid="rule-1"):
        self.priority, self.terms, self.id = priority, terms or {}, rid


class _Article:
    def __init__(self, keyword_priority=None):
        self.keyword_priority = keyword_priority


def main() -> int:
    roche_high = _Rule("high", {"company": ["Roche"], "asset": ["paracetamol"]}, "row-high")
    roche_low = _Rule("low", {"company": ["Roche"], "asset": ["cyclopara"]}, "row-low")

    # ── The band is the row's, verbatim ────────────────────────────────────────
    band, why = _band_for_article(roche_high, _Article())
    check("HIGH row -> HIGH (demotion is dead)", band == Priority.high, why)
    check("reason names the rule", "row-high" in why and "company=Roche" in why, why)

    band, why = _band_for_article(roche_low, _Article())
    check("LOW row -> LOW", band == Priority.low, why)

    # Same story, same company, different asset row -> different band. This is the
    # paracetamol/cyclopara case the design is built around.
    check(
        "identical company, different row -> different band",
        _band_for_article(roche_high, _Article())[0] != _band_for_article(roche_low, _Article())[0],
        "",
    )

    # The row wins over the ingest stamp even when they disagree.
    band, why = _band_for_article(roche_high, _Article(keyword_priority="low"))
    check("matched row outranks the ingest stamp", band == Priority.high, why)

    # ── The fallback ladder is total ──────────────────────────────────────────
    band, why = _band_for_article(None, _Article(keyword_priority="high"))
    check("no row -> ingest stamp is honoured undemoted", band == Priority.high, why)

    band, why = _band_for_article(None, _Article())
    check("no row, no stamp -> explicit default", band == _DEFAULT_PRIORITY, why)
    check("default is never None", band is not None, "")

    # A typo'd / unrecognised band on the row must not leak through as None: post-materiality
    # a None band renders no chip at all, i.e. a completely blank status row.
    band, why = _band_for_article(_Rule("Hgih"), _Article())
    check("garbage row band -> falls through, never None", band == _DEFAULT_PRIORITY, why)
    band, why = _band_for_article(_Rule(None), _Article(keyword_priority="medium"))
    check("null row band -> next rung of the ladder", band == Priority.medium, why)

    # ── Strongest matching row wins ───────────────────────────────────────────
    # match_entry_to_all_feeds returns the FIRST hit per feed, so the band sort is what makes
    # "strongest wins" true. rules_for_text re-asserts that sort before matching, so the answer
    # cannot depend on the order the caller built the list in. Both halves are gated here.
    check("band_rank orders high < medium < low", band_rank("high") < band_rank("medium") < band_rank("low"), "")
    check("band_rank puts unknown/None last", band_rank(None) > band_rank("low") and band_rank("Hgih") > band_rank("low"), "")

    text = "Roche reports results for paracetamol and cyclopara in breast cancer"
    picked_ids = []
    for order, rows in (("high-first", [roche_high, roche_low]), ("low-first", [roche_low, roche_high])):
        sorted_rows = sorted(rows, key=lambda r: band_rank(r.priority))   # what rules_for_text does
        got = match_entry_to_all_feeds(text, {"BC_HRP": sorted_rows}).get("BC_HRP")
        picked_ids.append(getattr(got, "id", None))
        check(f"multi-row match picks the HIGH row ({order} input)", getattr(got, "id", None) == "row-high",
              f"picked={getattr(got, 'id', None)}")
        if got is not None:
            check(f"…and the article inherits HIGH from it ({order})",
                  _band_for_article(got, _Article())[0] == Priority.high, "")

    check("list order cannot decide the band", len(set(picked_ids)) == 1, f"picked={picked_ids}")

    # ── The AND is real ───────────────────────────────────────────────────────
    # The asset column used to short-circuit: an asset hit matched the rule on its own. With the
    # band now inherited verbatim that would hand an article the band of a rule whose company
    # term the text never mentioned — the exact paracetamol/cyclopara confusion this design
    # exists to remove. Gated here because it is a matcher semantics change.
    from app.config import settings

    check("asset short-circuit ships OFF", settings.keyword_asset_short_circuit is False,
          f"{settings.keyword_asset_short_circuit}")

    asset_only = _Rule("high", {"asset": ["giredestrant"]}, "row-asset-only")
    both = _Rule("high", {"asset": ["paracetamol"], "company": ["Roche"]}, "row-both")

    def matches(rule, txt):
        return match_entry_to_all_feeds(txt, {"F": [rule]}).get("F") is not None

    check("AND rule needs BOTH columns", matches(both, "Roche launches paracetamol study"), "")
    check("AND rule rejects asset alone",
          not matches(both, "paracetamol study reports results"), "")
    check("AND rule rejects company alone",
          not matches(both, "Roche reports quarterly results"), "")
    # The regression the flag flip could easily have caused: an asset-only rule has no other
    # column to AND with, so excluding asset from the AND loop would make it unmatchable.
    check("asset-only rule still matches on its asset",
          matches(asset_only, "giredestrant meets primary endpoint"), "")
    check("asset-only rule does not match unrelated text",
          not matches(asset_only, "Roche reports quarterly results"), "")

    print()
    if FAILURES:
        print(f"FAILED ({len(FAILURES)}): {', '.join(FAILURES)}")
        return 1
    print("All priority-from-keyword-row gates passed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())

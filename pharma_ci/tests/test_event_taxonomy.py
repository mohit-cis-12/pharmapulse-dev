"""The Coverage console may only offer event types something can actually produce.

Four event vocabularies had drifted apart, and the drift was not cosmetic. `EVENT_WEIGHT` holds 29
keys and was the sole source of the console's event-type picker. Article enrichment emits 9 of
them. Measured on staging 2026-08-17 across **7,611 enriched articles**: those 9 account for 7,602,
and **18 of the 29 offered types had never appeared once**. Every view an analyst built on
`safety_alert`, `trial_results`, `partnership`, `label_change` or `pricing` matched nothing —
silently, forever.

It drifted the other way too: the live-events lane can emit `rd_day`, which is absent from
`EVENT_WEIGHT`, so no view could ever select those events.

`app/event_taxonomy.py` declares the vocabulary BY PRODUCER. The declarations cannot be imported
from their producers — one is a prose line inside the enrichment PROMPT, the other a comment above
a DB column — so these fixtures assert each declaration still matches its producer's source. A
change at either end fails here instead of silently re-opening the gap.

    docker compose -p pharmaci_staging run --rm --no-deps api python tests/test_event_taxonomy.py
"""
from __future__ import annotations

import ast
import re
import sys
from pathlib import Path

from app.event_taxonomy import (
    ARTICLE_EVENT_TYPES,
    EVENT_TYPES,
    LEGACY_EVENT_TYPES,
    LIVE_EVENT_TYPES,
    offerable_event_types,
    unproducible,
)

_ROOT = Path(__file__).resolve().parent.parent
FAILURES: list[str] = []


def check(name: str, cond: bool, detail: str = "") -> None:
    print(f"  [{'PASS' if cond else 'FAIL'}] {name}" + (f"  ({detail})" if detail else ""))
    if not cond:
        FAILURES.append(name)


def src(rel: str) -> str:
    return (_ROOT / rel).read_text(encoding="utf-8")


def main() -> int:
    print("-- the declaration matches what the ENRICHER's prompt actually allows --")
    llm = src("app/llm.py")
    blk = llm[llm.index('"event_type": one of'):llm.index('"companies": array')]
    prompt_types = {t for t in re.findall(r'"([a-z_]+)"', blk) if t != "event_type"}
    check("every type the prompt lists is declared",
          not (prompt_types - ARTICLE_EVENT_TYPES), str(sorted(prompt_types - ARTICLE_EVENT_TYPES)))
    check("every declared article type is in the prompt",
          not (ARTICLE_EVENT_TYPES - prompt_types), str(sorted(ARTICLE_EVENT_TYPES - prompt_types)))
    check("the enricher emits exactly 9 types", len(ARTICLE_EVENT_TYPES) == 9,
          f"{len(ARTICLE_EVENT_TYPES)}")

    print("\n-- the declaration matches the LIVE lane's column comment --")
    live = src("app/models/live_event.py")
    line = next(ln for ln in live.splitlines() if "earnings_call | investor_conference" in ln)
    live_types = {t.strip() for t in line.split("#", 1)[1].split("|")}
    check("every live type in the model comment is declared",
          not (live_types - LIVE_EVENT_TYPES), str(sorted(live_types - LIVE_EVENT_TYPES)))
    check("rd_day is declared — it was missing from EVENT_WEIGHT entirely",
          "rd_day" in LIVE_EVENT_TYPES,
          "so the console could never offer it and no view could select those events")

    print("\n-- the console offers ONLY what a producer can emit --")
    offered = set(offerable_event_types())
    check("nothing is offered that no producer emits",
          not (offered - EVENT_TYPES), str(sorted(offered - EVENT_TYPES)))
    check("every producible type is offered",
          not ((ARTICLE_EVENT_TYPES | LIVE_EVENT_TYPES) - offered),
          str(sorted((ARTICLE_EVENT_TYPES | LIVE_EVENT_TYPES) - offered)))
    for dead in ("safety_alert", "trial_results", "partnership", "label_change", "pricing",
                 "data_presentation", "medical_congress"):
        if dead in ("medical_congress",):
            check(f"{dead} IS offered — the live lane emits it", dead in offered)
        else:
            check(f"{dead} is NO LONGER offered — nothing emits it", dead not in offered,
                  "18 such types had never appeared across 7,611 enriched articles")

    print("\n-- the API reads the taxonomy, not the weight table --")
    fv = src("app/api/feed_views.py")
    check("criteria_options uses offerable_event_types()", "offerable_event_types()" in fv)
    # Strip comments first. The line explaining WHY the weight table is no longer used names it,
    # and matching that prose would fail the check the comment exists to document.
    code = "\n".join(ln.split("#", 1)[0] for ln in fv.splitlines())
    check("it no longer derives options from the weight table",
          "EVENT_WEIGHT" not in code,
          "a weight table is not a producer contract; a weight for an event nobody emits is a number")

    print("\n-- unproducible() names what would select nothing --")
    check("a dead type is reported", unproducible(["safety_alert", "trial_update"])
          == ["safety_alert"])
    check("a live type is NOT reported", unproducible(["earnings_call"]) == [])
    check("empty input is safe", unproducible(None) == [])

    print("\n-- the digest sections cover the article vocabulary --")
    et = src("workers/enrich_tasks.py")
    node = next(n for n in ast.walk(ast.parse(et))
                if isinstance(n, ast.AnnAssign)
                and getattr(n.target, "id", None) == "_DIGEST_SECTIONS")
    sections = ast.literal_eval(ast.get_source_segment(et, node.value))
    covered = {t for _name, types in sections for t in types}
    missing = ARTICLE_EVENT_TYPES - covered - {"other"}
    check("every article event type reaches a named digest section", not missing,
          f"uncovered: {sorted(missing)}" if missing
          else "'other' intentionally falls to the fallback section")

    print("\n-- LEGACY is for observed history only, not a parking lot --")
    check("legacy set is small", len(LEGACY_EVENT_TYPES) <= 3, str(sorted(LEGACY_EVENT_TYPES)))
    check("legacy types do not overlap the producers",
          not (LEGACY_EVENT_TYPES & (ARTICLE_EVENT_TYPES | LIVE_EVENT_TYPES)))

    print(f"\n{'FAILED: ' + '; '.join(FAILURES) if FAILURES else 'the picker offers only what exists'}")
    return 1 if FAILURES else 0


if __name__ == "__main__":
    sys.exit(main())

"""A trial an analyst NAMES must appear, whatever a search would have returned.

`fetch_landscape_studies` is the only way a trial has ever entered the landscape, and it is a
DISCOVERY tool: a condition query, interventional study types only, Phase 1-4 only, sorted by
last-update, capped at 200. Every one of those is correct for discovery and wrong for a trial
someone has written on a worksheet. Measured on production 2026-08-17: **107 of the 142 trials on
the KRAS workbook existed in no landscape table at all**, and a trial can be lost four independent
ways — observational study type, no phase at all (an expanded-access programme scores 0 and the
query path keeps only ``>= 1``; the Daraxonrasib row that reached the KRAS feed is exactly this),
position beyond the 200 most-recently-updated, or a condition that does not match the query.

Two properties carry the whole design and both are pinned below:

* the by-ID path applies **none** of those filters — otherwise it reproduces the bug it exists to
  fix, silently;
* the sync is **strictly additive**. ``landscape_trials.indication`` is a single 1:1 column and
  ``_upsert_trial`` setattr's every key, so re-syncing a trial already held under KRAS_PDAC would
  relabel it KRAS and move it off its child feed. 35 of the 142 are in that position.

And propagation, because ``landscape_trials`` is not what anything reads: the API, entitlements
and the scope gateway read ``trial_indications``. A populated landscape with an empty propagation
shows a client zero trials after a sync that reported success — already shipped once here.

Static + unit: no database, no network.

    docker compose -p pharmaci_staging run --rm --no-deps api python tests/test_tracked_trial_sync.py
"""
from __future__ import annotations

import ast
import inspect
import sys
from pathlib import Path

from app.clinicaltrials_landscape import (
    _ID_BATCH,
    fetch_landscape_studies,
    fetch_studies_by_id,
    sync_trial_ids,
)

_ROOT = Path(__file__).resolve().parent.parent
FAILURES: list[str] = []


def check(name: str, cond: bool, detail: str = "") -> None:
    print(f"  [{'PASS' if cond else 'FAIL'}] {name}" + (f"  ({detail})" if detail else ""))
    if not cond:
        FAILURES.append(name)


def body_of(fn) -> str:
    """A function's EXECUTABLE source, docstring and comments stripped.

    `inspect.getsource` returns the docstring too, and these functions document the very filters
    they must not apply — "NO phase floor" fails on the sentence explaining why there is no phase
    floor. A guard that trips on its own prose is worse than no guard, because it trains you to
    ignore it. Unparsing the AST drops docstrings and comments and leaves only what runs.
    """
    tree = ast.parse(inspect.getsource(fn).lstrip())
    node = tree.body[0]
    if (node.body and isinstance(node.body[0], ast.Expr)
            and isinstance(node.body[0].value, ast.Constant)
            and isinstance(node.body[0].value.value, str)):
        node.body = node.body[1:]          # drop the docstring
    return ast.unparse(tree)


def main() -> int:
    print("-- the QUERY path filters, and that is what loses a named trial --")
    q = body_of(fetch_landscape_studies)
    check("the query path filters to INTERVENTIONAL", "AREA[StudyType]INTERVENTIONAL" in q)
    check("the query path keeps only Phase 1-4", "phase_rank'] >= 1" in q,
          "an expanded-access programme scores 0 and is dropped")
    check("the query path is capped", "max_results" in q)
    check("the query path asks a CONDITION query", "query.cond" in q,
          "so a trial whose condition text differs never appears")

    print("\n-- the BY-ID path applies none of them --")
    b = body_of(fetch_studies_by_id)
    check("it queries by explicit IDs", "filter.ids" in b)
    check("NO study-type filter", "AREA[StudyType]" not in b,
          "an observational trial an analyst tracks must still appear")
    check("NO phase floor", "phase_rank" not in b,
          "the phase filter is the single most likely reason a tracked trial vanished")
    check("NO condition query", "query.cond" not in b)
    check("NO max_results cap", "max_results" not in b)
    check("it reuses the SAME parser", "_parse_study" in b,
          "rows must be identical in shape to the query path, or downstream breaks")
    check("it batches long ID lists", "_ID_BATCH" in b and _ID_BATCH <= 100,
          f"batch={_ID_BATCH} — a 142-trial list must not become one enormous URL")

    print("\n-- the sync is STRICTLY ADDITIVE --")
    s = body_of(sync_trial_ids)
    check("it looks up which trials already exist", "LandscapeTrial.nct_id.in_" in s)
    check("...and SKIPS them rather than upserting", "continue" in s,
          "_upsert_trial setattr's every key, so an upsert would relabel the indication")
    check("it counts what it actually added", "'added'" in s)
    check("existing rows are REPORTED, not hidden", "'already_present'" in s)
    check("IDs CT.gov did not return are reported", "'missing'" in s,
          "a typo on the worksheet and a withdrawn record both need a human")

    print("\n-- propagation, because landscape_trials is not what anything reads --")
    check("it propagates to trial_indications", "backfill_trial_indications" in s)
    check("...via the plane-guarded backfill, not a raw INSERT",
          "INSERT INTO trial_indications" not in s,
          "that write is guarded by assert_holds_plane; an uncoordinated writer is refused")
    check("propagation only runs when something was added", "if propagate and added" in s,
          "a no-op sync must not kick off a global plane rewrite")

    print("\n-- the CLI is safe by default --")
    cli = (_ROOT / "scripts/sync_tracked_trials.py")
    check("the CLI exists", cli.exists())
    if cli.exists():
        src = cli.read_text(encoding="utf-8")
        check("dry run is the default", '"--apply"' in src and "if not args.apply" in src)
        check("it refuses an unregistered feed", "get_enabled_keys" in src)
        check("it reads the SAME trial_ids.csv the rules use", "load_trial_id_rules" in src,
              "one file drives both alert rules and landscape membership")
        check("it reports how many are missing BEFORE writing", "MISSING from the landscape" in src)
        check("it verifies propagation after writing", "trial_indications" in src)
        check("it is syntactically valid", isinstance(ast.parse(src), ast.Module))

    print(f"\n{'FAILED: ' + '; '.join(FAILURES) if FAILURES else 'a named trial no longer depends on a search finding it'}")
    return 1 if FAILURES else 0


if __name__ == "__main__":
    sys.exit(main())

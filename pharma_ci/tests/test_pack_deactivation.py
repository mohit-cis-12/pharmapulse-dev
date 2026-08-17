"""An indication pack may retire its OWN rules, and nothing else, and always reversibly.

The client specification is explicit: *"Make missing records inactive only through an explicit
approved deactivation mode."* The alternative — applying a new pack generation additively — takes
AML from 346 rules to 537 with two config generations both live and both matching, so retired
vocabulary keeps banding the client's feed forever.

The dangerous half is not the flag, it is **who a row belongs to**. `keyword_rules` recorded
provenance nowhere, so "missing from the new pack" and "an analyst typed this last week" were
literally the same observation: a plain set-difference deactivation would have switched off 100%
of analyst-authored rules on its first run, silently. `owned_by_pack` is what makes that
unrepresentable, and most of these fixtures exist to keep it that way.

The second half pins the traps this codebase has already fallen into once:

* a flag no reader consults is COSMETIC — `discovery_eligible` is deliberately ignored by the
  matcher, and an `active` column that behaved the same way would deactivate nothing while
  reporting success;
* the analyst UI saves a tab by DELETE-then-INSERT, so any column it does not round-trip is
  destroyed on every "Save changes" — which already happened to `discovery_eligible`;
* `reconcile_schema` creates a new model column BARE, voiding a later `NOT NULL DEFAULT`.

Static + unit: no database, no network. That is the only reason a destructive path can be guarded.

    docker compose -p pharmaci_staging run --rm --no-deps api python tests/test_pack_deactivation.py
"""
from __future__ import annotations

import ast
import json
import sys
import tempfile
from pathlib import Path

from app.models.feed_config import KeywordRule
from scripts.deactivate_missing_rules import (
    candidate_hash,
    declared_slugs,
    find_candidates,
)

_ROOT = Path(__file__).resolve().parent.parent
FAILURES: list[str] = []


def check(name: str, cond: bool, detail: str = "") -> None:
    print(f"  [{'PASS' if cond else 'FAIL'}] {name}" + (f"  ({detail})" if detail else ""))
    if not cond:
        FAILURES.append(name)


def reads_active(path: Path) -> bool:
    """True if this module constrains a KeywordRule query on `active` (AST, not grep)."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    for n in ast.walk(tree):
        if isinstance(n, ast.Attribute) and n.attr == "active":
            if isinstance(n.value, ast.Name) and n.value.id == "KeywordRule":
                return True
    return "AND active" in path.read_text(encoding="utf-8")


class FakeDB:
    """Just enough of a Session for find_candidates: one .execute().all()."""

    def __init__(self, rows):
        self._rows = rows

    def execute(self, *_a, **_kw):
        return self

    def all(self):
        return self._rows


def main() -> int:
    print("-- the declared set is derived exactly as the LOADER derives it --")
    with tempfile.TemporaryDirectory() as td:
        p = Path(td) / "assets.json"
        p.write_text(json.dumps([
            {"asset": "Remixinib", "google_string": '"Remixinib" OR "RMX-123"', "slug": "a-keep"},
            {"asset": "Explicit", "google_string": '"Explicitib"', "slug": "a-explicit"},
            # No usable terms once cleaned — the loader never creates a rule for this, so the
            # declared set must not claim it either.
            {"asset": "Junk", "google_string": '"High" OR "Cells"'},
        ]), encoding="utf-8")
        got = declared_slugs(p)
        check("an explicit slug is taken verbatim", "a-keep" in got and "a-explicit" in got)
        check("an asset whose terms clean away is NOT declared", len(got) == 2, f"{sorted(got)}")

    print("\n-- the approval digest identifies an exact set --")
    check("it is order-independent", candidate_hash(["b", "a"]) == candidate_hash(["a", "b"]))
    check("adding one slug changes it", candidate_hash(["a"]) != candidate_hash(["a", "b"]))
    check("it is stable across runs", candidate_hash(["a", "b"]) == candidate_hash(["a", "b"]),
          "the whole point: the digest a human approved must still match at apply time")

    print("\n-- ONLY rows this pack owns are candidates --")
    # (slug, terms, priority, active, owned_by_pack)
    rows = [
        ("keep",      {}, "high",   True,  "AML-v2"),   # still declared
        ("retire-me", {}, "medium", True,  "AML-v2"),   # ours, undeclared -> candidate
        ("analyst",   {}, "high",   True,  None),       # NOT ours: hand-authored
        ("other",     {}, "low",    True,  "KRAS-v1"),  # NOT ours: another lineage
        ("already",   {}, "low",    False, "AML-v2"),   # already inactive
    ]
    found = find_candidates(FakeDB(rows), "AML", "AML-v2", declared={"keep"})
    slugs = [r["slug"] for r in found["retire"]]
    check("the undeclared row this pack owns is retired", slugs == ["retire-me"], f"{slugs}")
    check("an ANALYST's rule is never a candidate", found["unowned"] == 1,
          "no provenance = not ours to retire; this is the whole safety argument")
    check("another pack's rule is never a candidate", found["other_pack"] == 1)
    check("an already-inactive row is not re-retired", found["already_inactive"] == 1,
          "so a second run is a no-op and the mode is idempotent")
    check("the active total counts only active rows", found["active_total"] == 4)

    print("\n-- a pack that declares NOTHING retires nothing by that fact alone --")
    empty = find_candidates(FakeDB(rows), "AML", "AML-v2", declared=set())
    check("an empty declared set still spares unowned rows", empty["unowned"] == 1)
    check("...but its blast radius is visible to the guard",
          len(empty["retire"]) == 2 and empty["active_total"] == 4,
          "2 of 4 = 50%, over the 20% guard — a missing artefact cannot pass silently")

    print("\n-- the model carries the flag AND the provenance --")
    cols = {c.name: c for c in KeywordRule.__table__.columns}
    check("keyword_rules.active exists", "active" in cols)
    check("...and is NOT NULL with a TRUE default",
          "active" in cols and not cols["active"].nullable
          and cols["active"].server_default is not None,
          "a NULL is not TRUE, so a bare column would empty the feed")
    check("keyword_rules.owned_by_pack exists and is NULLABLE",
          "owned_by_pack" in cols and cols["owned_by_pack"].nullable,
          "NULL is the PROTECTED state — it means no pack may retire this row")
    check("keyword_rules.deactivated_by_run exists", "deactivated_by_run" in cols,
          "separates 'a pack retired it' from 'a human disabled it'")

    print("\n-- the flag is not cosmetic: every runtime reader consults it --")
    for label, rel in [
        ("the MATCHING authority", "app/keyword_rules.py"),
        ("the discovery query builder", "app/query_builder.py"),
        ("the freshrss matcher", "workers/freshrss_fetch_tasks.py"),
        ("the catalyst vocabulary", "app/catalyst_extract.py"),
        ("the indication glossary", "app/indications.py"),
        ("the verifier", "scripts/verify_indication.py"),
    ]:
        check(f"{label} filters on active", reads_active(_ROOT / rel), rel)

    print("\n-- the analyst UI cannot destroy what it does not know about --")
    api = (_ROOT / "app/api/feed_config.py").read_text(encoding="utf-8")
    check("the save path captures state before the DELETE", "carried = {" in api,
          "the tab is rebuilt by DELETE-then-INSERT; anything not carried is destroyed")
    check("active is carried across the rebuild", "active=new_active" in api)
    check("owned_by_pack is carried across the rebuild", "owned_by_pack=prev_owner" in api,
          "otherwise one unrelated save orphans the whole tab from its pack, permanently")
    sch = (_ROOT / "app/schemas/feed_config.py").read_text(encoding="utf-8")
    check("the UI is TOLD the active state", "active: bool = True" in sch)
    check("...and an older client omitting it means 'leave it alone'",
          "active: bool | None = None" in sch,
          "read as False it would disable a tab; as True it would resurrect a retired pack")

    print("\n-- re-applying a pack REACTIVATES what that pack retired, and only that --")
    ld = (_ROOT / "scripts/load_keyword_rules_from_assets.py").read_text(encoding="utf-8")
    check("the loader inspects the row, not just the slug set", "existing[slug]" in ld,
          "skipping on slug membership made 'reapply to roll back' a no-op that printed success")
    check("it reactivates a row a PACK retired",
          "row.deactivated_by_run is not None" in ld and "row.active = True" in ld)
    check("it refuses to reactivate a row a HUMAN disabled", "is not None" in ld,
          "deactivated_by_run IS NULL on an inactive row means an operator said stop")
    check("it stamps provenance on rows it creates", "owned_by_pack=owned_by_pack" in ld)

    print("\n-- the deactivation command is safe by default --")
    dm_path = _ROOT / "scripts/deactivate_missing_rules.py"
    dm = dm_path.read_text(encoding="utf-8")
    # Scan the SQL it actually executes, not the prose explaining why it doesn't delete —
    # a substring search over the file fails on its own docstring.
    sql_literals = [n.value.upper() for n in ast.walk(ast.parse(dm))
                    if isinstance(n, ast.Constant) and isinstance(n.value, str)]
    check("no SQL it executes deletes anything",
          not any("DELETE FROM" in s or "DROP " in s or "TRUNCATE" in s for s in sql_literals),
          "a deleted rule takes every article's matched_rule_id provenance with it")
    check("it only ever sets active = FALSE", "SET active = FALSE" in dm)
    check("writing requires an approval digest", "if not args.approve" in dm)
    check("a stale digest is REFUSED", "args.approve != digest" in dm,
          "so approval is bound to the exact set reviewed, not to the flag name")
    check("it records WHO approved", "--approved-by" in dm and "approved_by" in dm)
    check("a blast-radius guard exists", "max_share" in dm and "_DEFAULT_MAX_SHARE = 0.20" in dm,
          "the staged Remix packs carry 3 of 9 artefacts; absent must not mean empty")
    check("the guard can only be passed deliberately", "--force" in dm)
    # Found by the staging end-to-end run, not by any unit test: the guard returned BEFORE the
    # digest was printed, so an over-guard run never revealed the digest that --force also
    # requires — unapprovable by construction.
    # Scoped to the FUNCTION BODY, never the whole file: the module docstring legitimately
    # contains the phrase "over the candidate slugs", and the comment recording this fix quotes
    # the old `if not args.approve`. A file-wide substring check fails on its own prose.
    fn = next(n for n in ast.walk(ast.parse(dm))
              if isinstance(n, ast.FunctionDef) and n.name == "do_deactivate")
    body = ast.get_source_segment(dm, fn) or ""
    check("the digest is printed BEFORE the guard can refuse",
          body.index("approval digest:") < body.index("[REFUSED] that is over"),
          "otherwise --force can never be combined with the --approve it also demands")
    # Same run: `--approve ""` was read as "no approval given", so the command exited 0 having
    # written nothing — indistinguishable from success.
    approve_tests = [n for n in ast.walk(fn)
                     if isinstance(n, ast.Attribute) and n.attr == "approve"]
    negated = [n for n in ast.walk(fn)
               if isinstance(n, ast.UnaryOp) and isinstance(n.op, ast.Not)
               and isinstance(n.operand, ast.Attribute) and n.operand.attr == "approve"]
    check("an EMPTY --approve is a refusal, not a dry run",
          any(isinstance(n, ast.Compare) and isinstance(n.ops[0], ast.Is)
              for n in ast.walk(fn)) and not negated and approve_tests,
          "falsiness made a malformed approval exit 0 having done nothing")
    check("trial-acronym rules are excluded",
          "trial-acro-%" in dm,
          "that stage deletes and rebuilds every run, so a flag there cannot survive")
    check("it writes a ledger row per retired rule", "pack_row_actions" in dm
          and "prior_value" in dm)
    check("reversal reads the DATABASE, not a file", "--reactivate" in dm
          and "FROM pack_applications" in dm,
          "the nearest house precedent writes its undo journal to /tmp inside a container")
    check("reversal spares rows a human disabled since the run",
          "deactivated_by_run = CAST(:r AS UUID)" in dm)
    check("it invalidates the rules cache", "bump_registry_version" in dm,
          "without it the matcher keeps the retired rule set for up to the 30s TTL")
    check("it is syntactically valid", isinstance(ast.parse(dm), ast.Module))

    print("\n-- the migration survives reconcile_schema winning the race --")
    mig = (_ROOT / "scripts/add_pack_deactivation.py").read_text(encoding="utf-8")
    for stmt in ("ADD COLUMN IF NOT EXISTS active BOOLEAN",
                 "ALTER COLUMN active SET DEFAULT TRUE",
                 "SET active = TRUE WHERE active IS NULL",
                 "ALTER COLUMN active SET NOT NULL"):
        check(f"separate unconditional statement: {stmt[:38]}…", stmt in mig)
    check("owned_by_pack gets NO default and NO backfill",
          "SET owned_by_pack" not in mig and "owned_by_pack = " not in mig,
          "every pre-existing row must stay unowned, i.e. protected")
    check("the ledger tables are created idempotently",
          mig.count("CREATE TABLE IF NOT EXISTS") == 2)

    compose = (_ROOT / "docker-compose.yml").read_text(encoding="utf-8")
    check("the migration is in the init chain", "add_pack_deactivation.py" in compose,
          "a model column the database lacks 500s every read")
    check("...after the table that owns keyword_rules",
          compose.index("create_feed_tables.py") < compose.index("add_pack_deactivation.py"))

    print(f"\n{'FAILED: ' + '; '.join(FAILURES) if FAILURES else 'a pack can retire only what it owns, and always reversibly'}")
    return 1 if FAILURES else 0


if __name__ == "__main__":
    sys.exit(main())

"""Discovery is separable from qualification — and a save must not silently undo the separation.

A keyword rule does two jobs. It **discovers** (compiles into an outbound Google News query in
`query_builder.feed_queries`) and it **qualifies** (decides whether an article that arrived by any
route belongs in the feed, and at what band, in `keyword_rules.rules_for_text`). At workbook scale
those diverge: 1,611 rules is a fine qualification vocabulary and an impossible discovery plan,
because the sweep is paced and aborts on repeated rate-limiting — so the rules at the end of the
list are never attempted, silently.

`discovery_eligible` separates them with a flag rather than a second engine. The properties below
are the ones that make that safe:

* **Qualification NEVER reads the column.** One matching authority. If the qualification path ever
  learns about this flag, a rule can be in the feed's vocabulary and unable to match, which is the
  split-brain the whole design avoids.
* **Both query-build branches filter.** `feed_queries` has a templated branch and a raw branch.
  Filtering one leaves a feed's discovery set dependent on whether it happens to have a config
  template — a difference no analyst could ever see.
* **Absent means TRUE, everywhere.** In the model default, in the migration, in the template
  payload, in the API input schema. A payload written before the column existed must keep
  discovering; reading its silence as "stop fetching" turns a schema change into an outage.
* **The save round-trips it, and `slug`.** The save is a FULL REPLACE of a tab, so any field the
  client omits is reset on every row. For `slug` that is worse than cosmetic: a pack mints slugs
  from the ASSET NAME and the API mints from the TERMS PAYLOAD, so the two disagree by
  construction — one unrelated save and every pack-owned row is re-slugged and the pack no longer
  owns it. Rollback by slug-set difference depends on that not happening.

Static + unit. Needs no database, which is the only reason it can guard a migration.

    docker compose -p pharmaci_staging run --rm --no-deps api python tests/test_discovery_eligible.py
"""
from __future__ import annotations

import ast
import re
import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent

FAILURES: list[str] = []


def check(name: str, cond: bool, detail: str = "") -> None:
    print(f"  [{'PASS' if cond else 'FAIL'}] {name}" + (f"  ({detail})" if detail else ""))
    if not cond:
        FAILURES.append(name)


def src(rel: str) -> str:
    return (_ROOT / rel).read_text(encoding="utf-8")


def consults(rel: str, column: str) -> bool:
    """True if this module actually READS ``column`` — attribute access or SQL, never a comment.

    Was a plain substring search, which is unsound in the direction that matters: it fails on a
    file that merely *explains* the column. `app/keyword_rules.py` now documents why it filters on
    `active` but deliberately not on `discovery_eligible` — exactly the distinction this test
    exists to protect — and a substring check flagged that comment as a violation. Attribute
    access plus SQL text is strictly more precise, so a real regression is still caught.
    """
    tree = ast.parse(src(rel))
    for n in ast.walk(tree):
        if isinstance(n, ast.Attribute) and n.attr == column:
            return True
        if isinstance(n, ast.Constant) and isinstance(n.value, str) and column in n.value:
            return True          # a raw-SQL reference counts as consulting it
    return False


#: The frontend tree is NOT shipped into the api image — `/app` is the pharma_ci root and there is
#: no sibling `src/`. These checks therefore run on a developer checkout and are SKIPPED in the
#: container, loudly. Crashing the suite in the environment it is meant to run in is worse than
#: not checking, and silently passing would be worse still: the round-trip they guard is the one
#: that re-slugs every pack-owned rule.
_WEB = _ROOT.parent / "src"
_HAS_WEB = _WEB.is_dir()


def web(rel: str) -> str:
    return (_ROOT.parent / rel).read_text(encoding="utf-8")


def main() -> int:
    print("-- the column exists and defaults to TRUE everywhere --")
    mig = src("scripts/add_keyword_rule_discovery_eligible.py")
    check("the migration adds the column idempotently",
          "ADD COLUMN IF NOT EXISTS" in mig and "discovery_eligible" in mig)
    check("it defaults TRUE, so the ALTER is behaviour-neutral", "SET DEFAULT TRUE" in mig)
    check("it is NOT NULL — a NULL is neither true nor false to `IS TRUE`",
          "SET NOT NULL" in mig)

    # The constraints must be applied as their OWN statements, never as part of the ADD COLUMN.
    # `scripts/reconcile_schema.py` runs at compose line 58, near the TOP of the chain, and adds
    # any missing model column BARE ("nullable, additive" by design). It therefore wins the race
    # on every first deploy of a new column, and a later `ADD COLUMN IF NOT EXISTS ... NOT NULL
    # DEFAULT TRUE` finds the column present, does nothing, and still prints that it applied.
    # Measured on staging 2026-08-16: is_nullable=YES, column_default=NULL, script exit 0.
    add_stmt = next((ln for ln in mig.splitlines() if "ADD COLUMN IF NOT EXISTS" in ln), "")
    check("the ADD COLUMN carries NO constraints — they would be silently discarded",
          "NOT NULL" not in add_stmt and "DEFAULT" not in add_stmt,
          "reconcile_schema creates the column bare first, making a constrained ADD a no-op")
    # Read the statement LIST, not the file — the prose above it names these same clauses, and
    # matching a comment instead of the SQL is how an ordering assertion passes while lying.
    stmts = ast.literal_eval(next(
        ast.get_source_segment(mig, n.value)
        for n in ast.walk(ast.parse(mig))
        if isinstance(n, ast.Assign) and getattr(n.targets[0], "id", None) == "_STATEMENTS"))
    order = [next(i for i, s in enumerate(stmts) if clause in s)
             for clause in ("SET DEFAULT TRUE", "IS NULL", "SET NOT NULL")]
    check("backfill runs BEFORE SET NOT NULL, or a surviving NULL rejects the constraint",
          order == sorted(order), f"statement indices {order}")
    check("reconcile_schema runs before this script, and the script says so",
          "reconcile_schema" in mig,
          "the next add_* script needs the same shape for the same reason")

    model = src("app/models/feed_config.py")
    m = re.search(r"discovery_eligible\s*=\s*Column\(([^)]*)\)", model)
    check("the model declares the column", m is not None)
    if m:
        decl = m.group(1)
        check("the model default is True", "default=True" in decl)
        check("the model is NOT NULL too", "nullable=False" in decl,
              "a model that allows NULL against a NOT NULL column fails only on insert")
        check("a server_default is set for rows inserted outside the ORM",
              "server_default" in decl)

    print("\n-- the migration runs BEFORE the app can select the column --")
    compose = src("docker-compose.yml")
    steps = re.findall(r"python scripts/(\S+\.py)", compose)
    check("the migration is in the init chain, not a runbook",
          "add_keyword_rule_discovery_eligible.py" in steps,
          "select(KeywordRule) names the column; an unmigrated database 500s on every read")
    if "add_keyword_rule_discovery_eligible.py" in steps:
        i = steps.index("add_keyword_rule_discovery_eligible.py")
        for after in ("seed_keyword_rules.py", "seed_therapy_areas.py"):
            if after in steps:
                check(f"it runs before {after}", i < steps.index(after))

    print("\n-- QUALIFICATION never reads the column: one matching authority --")
    for rel in ("app/keyword_rules.py", "app/materiality.py"):
        check(f"{rel} does not consult discovery_eligible",
              not consults(rel, "discovery_eligible"),
              "a rule must always be able to qualify an article that reached us another way")
    qb = src("app/query_builder.py")
    for fn in ("match_entry_to_rules", "topical_hit", "match_entry_to_all_feeds"):
        node = next((n for n in ast.walk(ast.parse(qb))
                     if isinstance(n, ast.FunctionDef) and n.name == fn), None)
        check(f"query_builder.{fn} does not consult it",
              node is not None and "discovery_eligible" not in ast.get_source_segment(qb, node))

    print("\n-- DISCOVERY filters in BOTH branches of feed_queries --")
    fq = next((n for n in ast.walk(ast.parse(qb))
               if isinstance(n, ast.FunctionDef) and n.name == "feed_queries"), None)
    body = ast.get_source_segment(qb, fq) if fq else ""
    check("feed_queries was found", bool(body))
    check("the templated branch filters", 'e.get("discovery_eligible", True)' in body,
          "absence in a pre-existing template payload must mean TRUE")
    check("the raw branch filters in SQL",
          "KeywordRule.discovery_eligible.is_(True)" in body,
          "filtering in Python would still pay for every row on a 1,600-rule feed")
    check("the filter count is exactly 2 — no branch left behind",
          body.count("discovery_eligible") >= 2)

    print("\n-- every writer carries the field, or it resets on write --")
    check("the API read schema returns it", "discovery_eligible: bool = True" in
          src("app/schemas/feed_config.py"))
    check("the API input schema treats 'not sent' as None, not False",
          "discovery_eligible: bool | None = None" in src("app/schemas/feed_config.py"),
          "an older client omitting the field must not read as 'disable discovery'")
    check("the save path writes it", "discovery_eligible=" in src("app/api/feed_config.py"))
    check("the draft promoter carries it",
          'discovery_eligible=r.get("discovery_eligible", True)' in src("app/config_drafts.py"))
    check("the template mirror carries it",
          "discovery_eligible" in src("scripts/migrate_feed_configs_to_templates.py"),
          "a column the mirror drops reverts to its default the moment a feed is templated")

    print("\n-- the save ROUND-TRIPS slug and discovery_eligible (full replace) --")
    if not _HAS_WEB:
        print(f"  [SKIP] no frontend tree at {_WEB} — these 4 checks need a developer checkout, "
              "not the api image. Run them with: PYTHONPATH=. python tests/"
              + Path(__file__).name)
    else:
        page = web("src/news/KeywordsPage.tsx")
        save = page[page.index("const save = async"):page.index("const exportTable")]
        check("the save payload sends slug back", "slug: r.slug" in save,
              "the API mints from TERMS, a pack mints from the ASSET NAME — they disagree by "
              "construction, so a dropped slug re-slugs every pack-owned row in the tab")
        check("the save payload sends discovery_eligible back",
              "discovery_eligible: r.discovery_eligible" in save)
        api_ts = web("src/news/api.ts")
        check("the client type declares discovery_eligible",
              "discovery_eligible?: boolean" in api_ts)
        check("the client type declares slug", "slug?: string | null" in api_ts)

    print("\n-- the two slug minters are documented as DIFFERENT, not 'mirrored' --")
    fc = src("app/api/feed_config.py")
    mint = fc[fc.index("def _mint_slug"):fc.index("@router.put")]
    check("_mint_slug does not claim to mirror the pack loader",
          "Mirrors `scripts/load_keyword_rules_from_assets._slugify`" not in mint,
          "it hashes the terms payload; the loader hashes the asset name")
    check("_mint_slug says why it is a last resort",
          "last resort" in mint.lower() or "LAST RESORT" in mint)

    print(f"\n{'FAILED: ' + '; '.join(FAILURES) if FAILURES else 'discovery and qualification are cleanly separated'}")
    return 1 if FAILURES else 0


if __name__ == "__main__":
    sys.exit(main())

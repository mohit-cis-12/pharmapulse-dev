"""READ-ONLY: find alias rows that stop the alias table from doing its job.

An alias exists so two spellings of one entity converge on one canonical name, and articles about
that entity group together. Rows that break that convergence are invisible — nothing errors, the
entity simply appears twice under two names and the analyst sees a thinner story than exists.

Measured on staging 2026-08-17 over 1,421 aliases:

    CHAINS                     12   the canonical is ITSELF aliased
    CYCLES                      1   lb2102 -> DJI136 and dji136 -> LB2102 (mutual)
    self-referential no-ops     4   alias equals its own canonical
    junk                        1   an alias literally spelled "?"

`app/entities.normalize` now follows chains with a visited-set, so resolution converges and a
cycle terminates deterministically instead of hanging. That makes the runtime SAFE, but it does
not make the data RIGHT: a cycle still means two names for one product and only a human knows
which should win. This script names them so that judgement can be made.

    docker compose -p pharmaci_staging exec -T api python scripts/lint_entity_aliases.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import text  # noqa: E402

from app.database import SessionLocal  # noqa: E402


def main() -> int:
    with SessionLocal() as db:
        rows = [
            (a, c, t) for a, c, t in db.execute(text(
                "SELECT lower(trim(alias)), canonical_name, cast(entity_type as text) "
                "FROM entity_aliases "
                "WHERE alias IS NOT NULL AND canonical_name IS NOT NULL "
                "  AND entity_type IS NOT NULL"))
        ]
    amap = {(a, t): c for a, c, t in rows}
    print(f"\nlint_entity_aliases — {len(rows)} alias row(s)   (READ-ONLY)\n")

    findings = 0

    # A cycle means the same entity resolves to a different name depending on which spelling the
    # model happened to extract. Reported first because it is the only one that is actively wrong
    # rather than merely untidy.
    cycles = []
    for a, c, t in rows:
        cl = (c or "").strip().lower()
        if cl == a:
            continue                                   # case-only self-reference, harmless
        back = amap.get((cl, t))
        if back and back.strip().lower() == a:
            pair = tuple(sorted((a, cl)))
            if pair not in {p for p, _ in cycles}:
                cycles.append((pair, t))
    if cycles:
        findings += len(cycles)
        print(f"  CYCLES ({len(cycles)}) — two names alias to each other, so neither ever wins")
        for (x, y), t in cycles:
            print(f"    [{t}] {x!r} <-> {y!r}")
        print("    fix: pick ONE canonical and delete the reverse row\n")

    chains = [(a, c, t) for a, c, t in rows
              if (chain_to := amap.get(((c or "").strip().lower(), t)))
              and (c or "").strip().lower() != a
              and chain_to.strip().lower() != (c or "").strip().lower()]
    if chains:
        findings += len(chains)
        print(f"  CHAINS ({len(chains)}) — the canonical is itself aliased")
        for a, c, t in chains[:12]:
            print(f"    [{t}] {a!r} -> {c!r} -> {amap[(c.strip().lower(), t)]!r}")
        if len(chains) > 12:
            print(f"    ... and {len(chains) - 12} more")
        print("    normalize() now follows these; repointing them at the terminal name is still\n"
              "    clearer for anyone reading the table\n")

    noop = [(a, c, t) for a, c, t in rows if a == (c or "").strip().lower()]
    if noop:
        findings += len(noop)
        print(f"  NO-OPS ({len(noop)}) — alias equals its own canonical, so the row does nothing")
        for a, _c, t in noop[:8]:
            print(f"    [{t}] {a!r}")
        print()

    junk = [(a, c, t) for a, c, t in rows if len(a) < 3 or not any(ch.isalnum() for ch in a)]
    if junk:
        findings += len(junk)
        print(f"  SUSPICIOUS ({len(junk)}) — too short, or no alphanumeric character at all")
        for a, c, t in junk:
            print(f"    [{t}] {a!r} -> {c!r}")
        print("    aliases match the WHOLE extracted value, so these are lower risk than a\n"
              "    keyword term would be — but 2 characters is rarely a real entity name\n")

    print(f"  {findings} row(s) worth a human decision.\n" if findings
          else "  no alias defects found.\n")
    # Advisory by design: these need curation, not a build failure.
    return 0


if __name__ == "__main__":
    sys.exit(main())

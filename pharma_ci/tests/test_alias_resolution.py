"""Alias resolution CONVERGES, and a cycle in the data cannot hang or flip-flop.

An alias exists so two spellings of one entity land on one canonical name. Single-hop resolution
breaks that whenever the table is transitive, and staging's is: 12 aliases point at a name that is
itself aliased, so

    "NVS"      -> "Novartis"                    (stopped here)
    "Novartis" -> "Novartis Pharmaceuticals"    (stopped here)

put one company under two canonical names, and its articles never grouped.

Following the chain naively is not safe either, because the data contains a genuine mutual pair —
`lb2102 -> DJI136` and `dji136 -> LB2102` — which would loop forever. Resolution therefore carries
a visited-set and a hop cap, and the fixtures below pin BOTH properties: chains resolve to the
end, and a cycle terminates with a stable answer rather than hanging or alternating.

    docker compose -p pharmaci_staging run --rm --no-deps api python tests/test_alias_resolution.py
"""
from __future__ import annotations

import sys

from app.entities import normalize
from app.models.user import AliasEntityType

FAILURES: list[str] = []


def check(name: str, cond: bool, detail: str = "") -> None:
    print(f"  [{'PASS' if cond else 'FAIL'}] {name}" + (f"  ({detail})" if detail else ""))
    if not cond:
        FAILURES.append(name)


CO = AliasEntityType.company
PR = AliasEntityType.product


def amap(pairs, t=CO):
    return {(a.lower(), t.value): c for a, c in pairs}


def main() -> int:
    print("-- a chain resolves to its TERMINAL canonical --")
    # The real staging rows.
    m = amap([("nvs", "Novartis"), ("Novartis", "Novartis Pharmaceuticals")])
    check("NVS resolves all the way to Novartis Pharmaceuticals",
          normalize("NVS", CO, m) == "Novartis Pharmaceuticals",
          normalize("NVS", CO, m))
    check("and so does the intermediate spelling",
          normalize("Novartis", CO, m) == "Novartis Pharmaceuticals")
    check("both spellings converge on ONE name — the whole point of an alias",
          normalize("NVS", CO, m) == normalize("Novartis", CO, m))

    m3 = amap([("iab 57", "IAB57"), ("IAB57", "177Lu-DOTAGA-IAB57")], PR)
    check("a 3-link product chain resolves to the end",
          normalize("IAB 57", PR, m3) == "177Lu-DOTAGA-IAB57", normalize("IAB 57", PR, m3))

    print("\n-- a CYCLE terminates, deterministically --")
    # lb2102 <-> DJI136, both live on staging.
    cyc = amap([("lb2102", "DJI136"), ("dji136", "LB2102")], PR)
    a = normalize("LB2102", PR, cyc)
    b = normalize("LB2102", PR, cyc)
    check("resolving a cycle returns (does not hang)", isinstance(a, str) and a != "")
    check("the same input always gives the same answer", a == b, f"{a!r} vs {b!r}")
    check("it does not return to where it started", a.lower() != "lb2102", a)

    print("\n-- resolution is bounded --")
    long_chain = amap([(f"n{i}", f"n{i+1}") for i in range(40)])
    out = normalize("n0", CO, long_chain)
    check("a pathological chain stops at the hop cap rather than walking 40 links",
          out != "n40", out)
    check("and still returns a real string", isinstance(out, str) and out.startswith("n"), out)

    print("\n-- unaffected behaviour --")
    check("an unknown value is returned unchanged",
          normalize("Whoever Pharma", CO, {}) == "Whoever Pharma")
    check("a single-hop alias still works",
          normalize("GNFT", CO, amap([("gnft", "GENFIT")])) == "GENFIT")
    check("molecule names still case-canonicalise (WHO INN convention)",
          normalize("Semaglutide", AliasEntityType.molecule, {}) == "semaglutide",
          "so 'Semaglutide' and 'semaglutide' do not fragment into two entities")
    check("a self-referential row is a no-op, not a loop",
          normalize("GENFIT", CO, amap([("genfit", "GENFIT")])) == "GENFIT")

    print(f"\n{'FAILED: ' + '; '.join(FAILURES) if FAILURES else 'alias resolution converges'}")
    return 1 if FAILURES else 0


if __name__ == "__main__":
    sys.exit(main())

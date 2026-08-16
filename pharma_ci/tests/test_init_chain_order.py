"""The init chain seeds the registry BEFORE anything that iterates it.

Several seed scripts do `feeds = get_enabled_keys(db) or FALLBACK_FEEDS`. That fallback is
`["MASH", "AUD", "ALD"]` — a sensible offline default, and a silent wrong answer if it fires
because the registry has not been seeded yet rather than because the database is unreachable.

On a genuinely fresh database that is exactly what happened: `seed_feed_views.py` ran at
docker-compose step 96 and `seed_therapy_areas.py` at 113, so the views seeder saw an empty
`therapy_areas` table, fell back to three hardcoded keys, and every other registered feed got
nothing. It self-corrected on the second container boot, which is precisely why it survived — the
symptom is invisible unless you look at a first boot.

This test is a static read of `docker-compose.yml`. It needs no database and no container, which
is the only reason it can guard a file nothing else tests.

Note it does NOT fix the other half of the problem: a feed registered AFTER boot — every feed the
onboarding wizard creates — is never seen by these scripts at all, because they only run at
container start. That half is fixed at the read, by the lazy-create in
`app/api/feed_views.py:list_views`, and is covered by its own fixtures.

    docker compose -p pharmaci_staging run --rm --no-deps api python tests/test_init_chain_order.py
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

_COMPOSE = Path(__file__).resolve().parent.parent / "docker-compose.yml"

#: The registry seed. Everything in CONSUMERS reads `therapy_areas` and must run after it.
_REGISTRY = "seed_therapy_areas.py"

#: Scripts that iterate the enabled-feed registry and fall back to hardcoded keys when it is empty.
#: Each one's fallback is a correctness hazard, not just a cosmetic default:
#:   seed_feed_views      -> a feed with no views renders with no lens at all
#:   seed_filter_config   -> survivable (load_filter_config falls back to code defaults) but the
#:                           feed is then not configurable from the UI
#:   setup_competition_groups / seed_keyword_rules -> starter config lands on the wrong feeds
_CONSUMERS = (
    "setup_competition_groups.py",
    "seed_keyword_rules.py",
    "seed_filter_config.py",
    "seed_feed_views.py",
)

FAILURES: list[str] = []


def check(name: str, cond: bool, detail: str = "") -> None:
    print(f"  [{'PASS' if cond else 'FAIL'}] {name}" + (f"  ({detail})" if detail else ""))
    if not cond:
        FAILURES.append(name)


def main() -> int:
    if not _COMPOSE.is_file():
        print(f"  [FAIL] docker-compose.yml not found at {_COMPOSE}")
        return 1
    lines = _COMPOSE.read_text(encoding="utf-8").splitlines()

    steps: dict[str, int] = {}
    order: list[tuple[int, str]] = []
    for i, line in enumerate(lines, start=1):
        m = re.search(r"python scripts/(\S+\.py)", line)
        if m:
            steps.setdefault(m.group(1), i)
            order.append((i, m.group(1)))

    print(f"-- init chain: {len(order)} steps --\n")

    print("-- the chain is well formed --")
    unchained = [(n, s) for (n, s) in order[:-1] if not lines[n - 1].rstrip().endswith("&&")]
    check("every step but the last is chained with '&&'", not unchained,
          f"{unchained[:3]}" if unchained else "a missing && silently truncates container start")
    names = [s for _n, s in order]
    dupes = sorted({s for s in names if names.count(s) > 1})
    check("no step appears twice", not dupes, f"{dupes}" if dupes else "")

    print("\n-- the registry is seeded before anything that reads it --")
    reg_line = steps.get(_REGISTRY)
    check(f"{_REGISTRY} is in the chain", reg_line is not None)
    if reg_line is None:
        print("\nFAILED")
        return 1
    for consumer in _CONSUMERS:
        c_line = steps.get(consumer)
        if c_line is None:
            check(f"{consumer} is in the chain", False, "step missing entirely")
            continue
        check(f"{consumer} runs after the registry seed", c_line > reg_line,
              f"registry@{reg_line} vs consumer@{c_line}"
              + ("" if c_line > reg_line else
                 "  <-- would fall back to MASH/AUD/ALD on a fresh database"))

    print(f"\n{'FAILED: ' + '; '.join(FAILURES) if FAILURES else 'init chain order is correct'}")
    return 1 if FAILURES else 0


if __name__ == "__main__":
    sys.exit(main())

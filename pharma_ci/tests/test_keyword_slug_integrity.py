"""A keyword rule keeps its identity across a save, an edit and a reorder.

`slug` is the stable identity of a rule. `id` is not: saving a tab deletes every row and
re-inserts it, so each UUID churns on every "Save changes". Everything that needs to refer to a
specific rule across time refers to it by slug — the config resolver merges `keyword_rules` by
slug, and an indication pack owns its rows by slug so re-applying a pack updates rather than
duplicates.

The bug this pins: `save_keyword_rules` re-inserted without `slug=`, so **every save nulled every
slug in the tab**. `_pin_slugs` then re-derived `{tab}-{position}` — which meant that after an
analyst REORDERED the rows, the same slug landed on a DIFFERENT rule. A per-slug attribute
(a pack's ownership marker, a `discovery_eligible` flag, a template override) therefore
transplanted silently onto the wrong rule. Nothing surfaced an error at any point.

Why the slug is content-derived rather than position-derived: reordering is the single most common
edit an analyst makes, and a position-derived key is unstable under exactly that operation.

    docker compose -p pharmaci_staging run --rm --no-deps api python tests/test_keyword_slug_integrity.py
"""
from __future__ import annotations

import sys

from app.api.feed_config import _mint_slug

FAILURES: list[str] = []


def check(name: str, cond: bool, detail: str = "") -> None:
    print(f"  [{'PASS' if cond else 'FAIL'}] {name}" + (f"  ({detail})" if detail else ""))
    if not cond:
        FAILURES.append(name)


KISQALI = {"asset": ["Kisqali", "Ribociclib", "LEE011"], "company": ["Novartis"]}
TRODELVY = {"asset": ["Trodelvy", "Sacituzumab Govitecan"], "company": ["Gilead Sciences"]}


def simulate_save(rules: list[dict], tab: str = "asset") -> list[dict]:
    """What `save_keyword_rules` now does to a submitted list.

    Transcribed rather than imported because the real function needs a DB session, a live feed and
    a permission dependency. The fixtures here are about the IDENTITY RULE; the wiring is covered
    by `test_intra_project_imports`.
    """
    seen: set[str] = set()
    out = []
    for i, r in enumerate(rules):
        slug = (r.get("slug") or "").strip() or _mint_slug(tab, r.get("terms") or {})
        if slug in seen:
            slug = f"{slug}-{i}"
        seen.add(slug)
        out.append({**r, "slug": slug, "position": i})
    return out


def main() -> int:
    print("-- a new rule gets a slug, and it is derived from its own terms --")
    saved = simulate_save([{"terms": KISQALI, "priority": "high"}])
    check("a rule submitted with no slug receives one", bool(saved[0]["slug"]), saved[0]["slug"])
    check("the slug is derived from the terms, not the position",
          saved[0]["slug"] == _mint_slug("asset", KISQALI))

    print("\n-- THE BUG: a save must not null the slug --")
    round_tripped = simulate_save(saved)
    check("saving an existing rule preserves its slug",
          round_tripped[0]["slug"] == saved[0]["slug"],
          f"{saved[0]['slug']} -> {round_tripped[0]['slug']}")
    check("no slug is ever None or empty after a save",
          all(r["slug"] for r in round_tripped))

    print("\n-- THE WORSE BUG: a reorder must not move a slug to another rule --")
    two = simulate_save([{"terms": KISQALI, "priority": "high"},
                         {"terms": TRODELVY, "priority": "high"}])
    kisqali_slug, trodelvy_slug = two[0]["slug"], two[1]["slug"]
    check("two different rules get different slugs", kisqali_slug != trodelvy_slug)
    # the analyst drags Trodelvy above Kisqali and saves
    reordered = simulate_save([two[1], two[0]])
    check("after a reorder, Trodelvy keeps ITS slug",
          reordered[0]["slug"] == trodelvy_slug,
          "position-derived slugs would have handed it Kisqali's")
    check("after a reorder, Kisqali keeps ITS slug",
          reordered[1]["slug"] == kisqali_slug)
    check("positions did change (the reorder was real)",
          reordered[0]["position"] == 0 and reordered[1]["position"] == 1)

    print("\n-- editing the terms mints a NEW identity, which is correct --")
    edited = simulate_save([{"terms": {**KISQALI, "asset": KISQALI["asset"] + ["Kryxana"]},
                             "priority": "high"}])
    check("changing the terms changes the slug", edited[0]["slug"] != kisqali_slug,
          "a rule that now matches different things is a different rule")

    print("\n-- stability and collision properties --")
    check("key order in the terms dict does not affect the slug",
          _mint_slug("asset", {"asset": ["A"], "company": ["B"]})
          == _mint_slug("asset", {"company": ["B"], "asset": ["A"]}))
    check("the same rule in a different tab gets a different slug",
          _mint_slug("asset", KISQALI) != _mint_slug("company", KISQALI))
    check("an empty rule still gets a usable slug", bool(_mint_slug("asset", {})))
    dupes = simulate_save([{"terms": KISQALI}, {"terms": KISQALI}])
    check("two identical rules are disambiguated rather than colliding",
          dupes[0]["slug"] != dupes[1]["slug"],
          "an ambiguous merge key is worse than a suffixed one")

    print(f"\n{'FAILED: ' + '; '.join(FAILURES) if FAILURES else 'slug identity holds across save, reorder and edit'}")
    return 1 if FAILURES else 0


if __name__ == "__main__":
    sys.exit(main())

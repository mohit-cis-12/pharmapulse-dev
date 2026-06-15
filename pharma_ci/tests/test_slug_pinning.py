"""P3 slug-pinning acceptance — stable merge keys for the keyword_rules & alert_criteria templates.

The config_resolver merges keyword_rules list-by-``slug`` and alert_criteria set-by-``(topic_slug,
group_no)``, so every KeywordRule needs a per-feed-stable ``slug`` and every AlertTopic needs a
catalogue-unique ``slug`` BEFORE those objects can be templated (P3-B). This proves the slug-writing
seeds (seed_keyword_rules._pin_slugs, seed_alert_topics) leave the live tables fully pinned:

* unit — ``_slugify`` / ``_unique`` (readable, deterministic, collision-suffixed);
* live invariant (read-only) — no NULL slug remains; KeywordRule slugs are unique WITHIN a feed,
  AlertTopic slugs are unique across the catalogue.

Run AFTER seed_keyword_rules.py + seed_alert_topics.py (the init chain order):
    docker compose -p pharmaci_staging run --rm --no-deps api python tests/test_slug_pinning.py
"""
from __future__ import annotations

import sys

from sqlalchemy import func, select, text

from app.database import SessionLocal
from app.models.feed_config import AlertTopic, KeywordRule
from scripts.seed_alert_topics import _slugify, _unique

FAILURES: list[str] = []


def check(name: str, cond: bool, detail: str = "") -> None:
    print(f"  [{'PASS' if cond else 'FAIL'}] {name}" + (f"  ({detail})" if detail else ""))
    if not cond:
        FAILURES.append(name)


def main() -> int:
    # ── unit: the slug helpers ──
    check("_slugify lowercases + hyphenates + trims",
          _slugify("Phase 3 trial results!") == "phase-3-trial-results", _slugify("Phase 3 trial results!"))
    check("_slugify never returns empty", _slugify("***") == "topic", _slugify("***"))
    check("_slugify caps at 64 chars", len(_slugify("x" * 200)) <= 64, str(len(_slugify("x" * 200))))
    taken: set[str] = set()
    a, b, c = _unique("dup", taken), _unique("dup", taken), _unique("dup", taken)
    check("_unique suffixes collisions deterministically", (a, b, c) == ("dup", "dup-2", "dup-3"), str((a, b, c)))

    # ── live invariant ──
    db = SessionLocal()
    try:
        kr_null = db.execute(select(func.count()).select_from(KeywordRule)
                             .where(KeywordRule.slug.is_(None))).scalar_one()
        check("every keyword_rule has a slug", kr_null == 0, f"{kr_null} NULL")

        at_total = db.execute(select(func.count()).select_from(AlertTopic)).scalar_one()
        at_null = db.execute(select(func.count()).select_from(AlertTopic)
                            .where(AlertTopic.slug.is_(None))).scalar_one()
        check("every alert_topic has a slug", at_null == 0, f"{at_null} NULL of {at_total}")

        at_distinct = db.execute(select(func.count(func.distinct(AlertTopic.slug)))
                                .where(AlertTopic.slug.isnot(None))).scalar_one()
        at_have = at_total - at_null
        check("alert_topic slugs are unique across the catalogue",
              at_distinct == at_have, f"{at_distinct} distinct of {at_have}")

        # KeywordRule slugs unique WITHIN each feed
        dup_feed = db.execute(text(
            "SELECT feed_key, slug, count(*) c FROM keyword_rules "
            "WHERE slug IS NOT NULL GROUP BY feed_key, slug HAVING count(*) > 1 LIMIT 1"
        )).first()
        check("keyword_rule slugs are unique within each feed",
              dup_feed is None, str(dup_feed))
    finally:
        db.close()

    print()
    if FAILURES:
        print(f"RESULT: FAIL ({len(FAILURES)} failing): {', '.join(FAILURES)}")
        return 1
    print("RESULT: PASS — slug-pinning: keyword_rules pinned per-feed-unique, alert_topics pinned "
          "catalogue-unique, no NULL slug remains (P3 merge-key prerequisite)")
    return 0


if __name__ == "__main__":
    sys.exit(main())

"""P3-B/D3 consumer zero-diff — alert_criteria.load_criteria / load_groups through the resolver.

Two parts:
* **live zero-diff** — for every seeded feed, resolved == legacy for load_criteria (cells+filters)
  and load_groups (the 3 feeds have populated competition groups, so load_groups is meaningfully
  exercised; alert_criteria/filters are empty today → both empty).
* **synthetic mapping** — a throwaway feed on a class whose template has NON-empty alert_criteria
  (a real topic_slug), alert_filter and competition_groups, so the resolved path's slug→label cell
  mapping and group int-keying are proven against hand-computed expectations (the live data can't,
  since no cells are checked yet).

Toggles the in-process flag; self-cleaning.
    docker compose -p pharmaci_staging run --rm --no-deps api python tests/test_alert_criteria_consumer.py
"""
from __future__ import annotations

import sys

from sqlalchemy import select, text

from app.alert_criteria import load_criteria, load_groups
from app.config import settings
from app.database import SessionLocal
from app.models.config_template import ConfigTemplate
from app.models.feed_config import AlertTopic
from app.models.therapy_area import TherapyArea
from scripts.migrate_feed_configs_to_templates import _target_feeds

FAILURES: list[str] = []
_CLASS, _FEED = "ZZ-alert-class", "ZZALERT"


def check(name: str, cond: bool, detail: str = "") -> None:
    print(f"  [{'PASS' if cond else 'FAIL'}] {name}" + (f"  ({detail})" if detail else ""))
    if not cond:
        FAILURES.append(name)


def main() -> int:
    original = settings.config_template_enabled
    db = SessionLocal()
    try:
        # ── part 1: live zero-diff ──
        feeds = _target_feeds(db)
        check("seeded feeds present", len(feeds) >= 1, str(feeds))
        for feed_key in feeds:
            settings.config_template_enabled = False
            leg_c, leg_g = load_criteria(db, feed_key), load_groups(db, feed_key)
            settings.config_template_enabled = True
            res_c, res_g = load_criteria(db, feed_key), load_groups(db, feed_key)
            check(f"{feed_key}: load_criteria resolved == legacy", res_c == leg_c,
                  "" if res_c == leg_c else f"resolved={res_c!r} legacy={leg_c!r}")
            check(f"{feed_key}: load_groups resolved == legacy", res_g == leg_g,
                  "" if res_g == leg_g else f"resolved={res_g!r} legacy={leg_g!r}")

        # ── part 2: synthetic mapping (a real topic slug → label, non-empty filter + groups) ──
        slug, label = db.execute(
            select(AlertTopic.slug, AlertTopic.label).where(AlertTopic.slug.isnot(None)).limit(1)
        ).first()
        db.add(ConfigTemplate(class_key=_CLASS, label="ZZ alert class", payload={
            "alert_criteria": [{"topic_slug": slug, "band": "medium"}],
            "alert_filter": {"company": ["Acme"], "asset": []},
            "competition_groups": {"1": {"name": "G1", "members": ["Novo", " ", "Lilly"]},
                                   "3": {"name": "G3", "members": []}},
        }))
        db.flush()
        db.add(TherapyArea(key=_FEED, label="ZZ alert feed", position=996, enabled=False,
                           config_template_key=_CLASS))
        db.commit()

        settings.config_template_enabled = True
        crit = load_criteria(db, _FEED)
        check("synthetic: cell maps topic_slug → (label, band)",
              crit["cells"] == {(label, "medium")}, str(crit["cells"]))
        check("synthetic: filters come through whole-doc",
              crit["filters"] == {"company": ["Acme"], "asset": []}, str(crit["filters"]))
        grp = load_groups(db, _FEED)
        check("synthetic: groups int-keyed, lowercased, blanks dropped, empties kept",
              grp == {1: ["novo", "lilly"], 3: []}, str(grp))
    finally:
        settings.config_template_enabled = original
        db.execute(text("DELETE FROM therapy_areas WHERE key = :k"), {"k": _FEED})
        db.execute(text("DELETE FROM config_templates WHERE class_key = :c"), {"c": _CLASS})
        db.commit()
        db.close()

    print()
    if FAILURES:
        print(f"RESULT: FAIL ({len(FAILURES)} failing): {', '.join(FAILURES)}")
        return 1
    print("RESULT: PASS — load_criteria/load_groups read through config_resolver byte-identical to the "
          "raw rows; slug→label cells + group int-keying proven (P3-B/D3 consumer zero-diff)")
    return 0


if __name__ == "__main__":
    sys.exit(main())

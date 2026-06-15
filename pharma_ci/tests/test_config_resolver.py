"""P3-A1/A2/A3/A4 acceptance — the Config-as-Template engine (resolver + inheritance + merge spec).

Proves the template ENGINE in isolation (no live consumer is wired to it yet, so zero behavior risk):
the ConfigTemplate ORM over the P0-A0 table; A3 inheritance (child class overrides parent, null
child field falls back to parent) with a cycle-guard; the A4 merge rules per object kind (keyword_rules
list-by-slug with __deleted__ tombstone, views list-by-name, alert_criteria set add/remove,
competition_groups members ∪ add − remove, alert_filter whole-doc replace-on-present, filter_config
per-field scalar-replace / list add-remove); and A2 resolve (feed→class chain ⊕ optional override doc).
Throwaway ZZ* class keys + a ZZCFG therapy_area; self-cleaning.

    docker compose -p pharmaci_staging run --rm --no-deps api python tests/test_config_resolver.py
"""
from __future__ import annotations

import sys

from sqlalchemy import text

from app import config_resolver as R
from app.config_resolver import _apply, _chain, _merged_payload
from app.database import SessionLocal
from app.models.config_template import ConfigTemplate
from app.models.therapy_area import TherapyArea

FAILURES: list[str] = []
_BASE, _CHILD, _CYC = "ZZ-base", "ZZ-child", "ZZ-cyc"
_FEED = "ZZCFG"


def check(name: str, cond: bool, detail: str = "") -> None:
    print(f"  [{'PASS' if cond else 'FAIL'}] {name}" + (f"  ({detail})" if detail else ""))
    if not cond:
        FAILURES.append(name)


def main() -> int:
    db = SessionLocal()
    try:
        try:
            # ── A4 merge primitives (pure functions) ──
            kr = _apply([{"slug": "r1", "p": "hi"}, {"slug": "r2"}],
                        [{"slug": "r2", "p": "lo"}, {"slug": "r3"}, {"slug": "r1", "__deleted__": True}],
                        "keyword_rules")
            check("keyword_rules list-by-slug: r1 tombstoned, r2 replaced, r3 appended",
                  [r["slug"] for r in kr] == ["r2", "r3"] and kr[0].get("p") == "lo", str(kr))
            ac = _apply([{"topic_slug": "t1", "group_no": 1}, {"topic_slug": "t2", "group_no": 1}],
                        {"add": [{"topic_slug": "t3", "group_no": 2}], "remove": [{"topic_slug": "t1", "group_no": 1}]},
                        "alert_criteria")
            check("alert_criteria set add/remove",
                  {(c["topic_slug"], c["group_no"]) for c in ac} == {("t2", 1), ("t3", 2)}, str(ac))
            cg = _apply({"1": {"name": "Large Pharma", "members": ["Novo", "Lilly"]}},
                        {"1": {"add": ["Pfizer"], "remove": ["Lilly"]}}, "competition_groups")
            check("competition_groups members ∪ add − remove",
                  cg["1"]["members"] == ["Novo", "Pfizer"] and cg["1"]["name"] == "Large Pharma", str(cg))
            af = _apply({"company": ["X"], "asset": []}, {"company": ["Y"]}, "alert_filter")
            check("alert_filter whole-doc replace-on-present", af == {"company": ["Y"], "asset": []}, str(af))
            fc = _apply({"include_keywords": ["k1"], "recency_hours": 24},
                        {"recency_hours": 48, "include_keywords": {"add": ["k2"], "remove": ["k1"]}}, "filter_config")
            check("filter_config per-field (scalar replace + list add/remove)",
                  fc == {"include_keywords": ["k2"], "recency_hours": 48}, str(fc))

            # ── seed throwaway templates (base ← child) + a feed pointing at the child ──
            db.add(ConfigTemplate(class_key=_BASE, label="ZZ base", payload={
                "keyword_rules": [{"slug": "r1", "p": "hi"}, {"slug": "r2"}],
                "views": [{"name": "Everything"}, {"name": "On-topic"}],
                "competition_groups": {"1": {"name": "Large Pharma", "members": ["Novo", "Lilly"]}},
                "filter_config": {"include_keywords": ["k1"], "recency_hours": 24},
            }))
            db.add(ConfigTemplate(class_key=_CHILD, parent_class_key=_BASE, label="ZZ child", payload={
                "keyword_rules": [{"slug": "r2", "p": "lo"}, {"slug": "r3"}, {"slug": "r1", "__deleted__": True}],
                "competition_groups": {"1": {"add": ["Pfizer"], "remove": ["Lilly"]}},
                "filter_config": {"recency_hours": 48},
            }))
            db.add(ConfigTemplate(class_key=_CYC, parent_class_key=_CYC, label="ZZ cycle"))  # self-cycle
            db.flush()
            db.add(TherapyArea(key=_FEED, label="ZZ config feed", position=999, enabled=False,
                               config_template_key=_CHILD))
            db.commit()

            check("cycle-guard: a self-referential parent chain terminates",
                  len(_chain(db, _CYC)) == 1, str([t.class_key for t in _chain(db, _CYC)]))

            merged = _merged_payload(db, _CHILD)
            check("A3 inheritance: keyword_rules fold (child overrides parent by slug + tombstone)",
                  [r["slug"] for r in merged["keyword_rules"]] == ["r2", "r3"], str(merged.get("keyword_rules")))
            check("A3 fallback: 'views' (no child delta) falls back to parent",
                  [v["name"] for v in merged["views"]] == ["Everything", "On-topic"], str(merged.get("views")))
            check("A3 inheritance: competition_groups delta applied over parent",
                  merged["competition_groups"]["1"]["members"] == ["Novo", "Pfizer"], "")
            check("A3 inheritance: filter_config recency overridden, include inherited",
                  merged["filter_config"] == {"include_keywords": ["k1"], "recency_hours": 48}, str(merged.get("filter_config")))

            # ── A2 resolve(feed) ──
            check("A2 resolve(feed, keyword_rules) = chain effective",
                  [r["slug"] for r in R.resolve(db, _FEED, "keyword_rules")] == ["r2", "r3"], "")
            check("A2 resolve with a feed OVERRIDE doc applies on top (whole-doc alert_filter)",
                  R.resolve(db, _FEED, "alert_filter", overrides={"alert_filter": {"company": ["Z"]}})
                  == {"company": ["Z"]}, "")
            check("A2 resolve returns None for a feed with no class template",
                  R.resolve(db, "ZZNOCLASS", "views") is None, "")
            ra = R.resolve_all(db, _FEED)
            check("A2 resolve_all returns every templatable kind",
                  ra is not None and set(ra) == set(R.MERGE_SPEC), str(sorted(ra or {})))
        finally:
            db.rollback()
            db.execute(text("DELETE FROM therapy_areas WHERE key = :k"), {"k": _FEED})
            db.execute(text("DELETE FROM config_templates WHERE class_key IN (:a,:b,:c)"),
                       {"a": _BASE, "b": _CHILD, "c": _CYC})
            db.commit()
    finally:
        db.close()

    print()
    if FAILURES:
        print(f"RESULT: FAIL ({len(FAILURES)} failing): {', '.join(FAILURES)}")
        return 1
    print("RESULT: PASS — Config-as-Template engine: ConfigTemplate ORM, A3 inheritance (deepest-wins "
          "+ parent fallback + cycle-guard), A4 merge rules (slug/name list + tombstone, set add/remove, "
          "group members, whole-doc, field-merge), A2 resolve + override (P3-A1/A2/A3/A4)")
    return 0


if __name__ == "__main__":
    sys.exit(main())

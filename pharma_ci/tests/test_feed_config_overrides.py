"""P3-B1 acceptance — the per-feed override STORE (``feed_config_overrides``) + resolver auto-load.

Proves ``effective = template ⊕ stored-overrides`` in ISOLATION (no live consumer wired yet → zero
behavior risk): a bare ``resolve(db, feed_key, kind)`` now auto-loads the feed's override row and
folds its deltas through the SAME A4 merge primitives used for inheritance; a feed with no override
row still returns the pure class template; and an explicit ``overrides`` arg bypasses the store
(``{}`` forces pure-template). Throwaway ZZ* class keys + a ZZOVR therapy_area + its override row;
self-cleaning.

    docker compose -p pharmaci_staging run --rm --no-deps api python tests/test_feed_config_overrides.py
"""
from __future__ import annotations

import sys

from sqlalchemy import text

from app import config_resolver as R
from app.config_resolver import _overrides_for
from app.database import SessionLocal
from app.models.config_template import ConfigTemplate
from app.models.feed_config_override import FeedConfigOverride
from app.models.therapy_area import TherapyArea

FAILURES: list[str] = []
_CLASS = "ZZ-ovr-class"
_FEED = "ZZOVR"        # has an override row
_FEED_BARE = "ZZBARE"  # same class, no override row


def check(name: str, cond: bool, detail: str = "") -> None:
    print(f"  [{'PASS' if cond else 'FAIL'}] {name}" + (f"  ({detail})" if detail else ""))
    if not cond:
        FAILURES.append(name)


def main() -> int:
    db = SessionLocal()
    try:
        try:
            # ── a class template + two feeds on it (one with overrides, one bare) ──
            db.add(ConfigTemplate(class_key=_CLASS, label="ZZ ovr class", payload={
                "keyword_rules": [{"slug": "r1", "p": "hi"}, {"slug": "r2", "p": "mid"}],
                "filter_config": {"include_keywords": ["k1"], "recency_hours": 24},
                "competition_groups": {"1": {"name": "Large Pharma", "members": ["Novo", "Lilly"]}},
            }))
            db.flush()
            db.add(TherapyArea(key=_FEED, label="ZZ ovr feed", position=998, enabled=False,
                               config_template_key=_CLASS))
            db.add(TherapyArea(key=_FEED_BARE, label="ZZ bare feed", position=997, enabled=False,
                               config_template_key=_CLASS))
            db.flush()
            # the feed's sparse deltas: tombstone r1, replace r2, add r9; bump recency; add a group member
            db.add(FeedConfigOverride(feed_key=_FEED, payload={
                "keyword_rules": [{"slug": "r1", "__deleted__": True},
                                  {"slug": "r2", "p": "LOW"}, {"slug": "r9", "p": "new"}],
                "filter_config": {"recency_hours": 72},
                "competition_groups": {"1": {"add": ["Pfizer"], "remove": ["Lilly"]}},
                "alert_filter": {"company": ["Acme"]},
            }))
            db.commit()

            # ── _overrides_for ──
            check("_overrides_for returns the stored doc",
                  _overrides_for(db, _FEED).get("filter_config") == {"recency_hours": 72}, "")
            check("_overrides_for returns {} for a feed with no override row",
                  _overrides_for(db, _FEED_BARE) == {}, str(_overrides_for(db, _FEED_BARE)))

            # ── bare resolve auto-loads the store ──
            kr = R.resolve(db, _FEED, "keyword_rules")
            check("resolve auto-folds store: r1 tombstoned, r2 replaced, r9 appended",
                  [r["slug"] for r in kr] == ["r2", "r9"] and kr[0]["p"] == "LOW", str(kr))
            fc = R.resolve(db, _FEED, "filter_config")
            check("resolve auto-folds store: recency overridden, include inherited",
                  fc == {"include_keywords": ["k1"], "recency_hours": 72}, str(fc))
            cg = R.resolve(db, _FEED, "competition_groups")
            check("resolve auto-folds store: group members ∪ add − remove",
                  cg["1"]["members"] == ["Novo", "Pfizer"], str(cg.get("1")))
            af = R.resolve(db, _FEED, "alert_filter")
            check("resolve auto-folds store: whole-doc alert_filter from store only",
                  af == {"company": ["Acme"]}, str(af))

            # ── a feed on the same class but with NO override row = pure template ──
            kr_bare = R.resolve(db, _FEED_BARE, "keyword_rules")
            check("bare feed (no override row) = pure class template",
                  [r["slug"] for r in kr_bare] == ["r1", "r2"], str(kr_bare))

            # ── explicit overrides bypass the store ──
            check("explicit overrides={} forces pure class template (ignores store)",
                  [r["slug"] for r in R.resolve(db, _FEED, "keyword_rules", overrides={})] == ["r1", "r2"], "")
            check("explicit overrides arg beats the store",
                  R.resolve(db, _FEED, "filter_config",
                            overrides={"filter_config": {"recency_hours": 999}})["recency_hours"] == 999, "")

            # ── resolve_all loads the store once and folds every kind ──
            ra = R.resolve_all(db, _FEED)
            check("resolve_all folds store across kinds",
                  ra is not None and [r["slug"] for r in ra["keyword_rules"]] == ["r2", "r9"]
                  and ra["filter_config"]["recency_hours"] == 72, "")
        finally:
            db.rollback()
            db.execute(text("DELETE FROM feed_config_overrides WHERE feed_key = :f"), {"f": _FEED})
            db.execute(text("DELETE FROM therapy_areas WHERE key IN (:a,:b)"),
                       {"a": _FEED, "b": _FEED_BARE})
            db.execute(text("DELETE FROM config_templates WHERE class_key = :c"), {"c": _CLASS})
            db.commit()
    finally:
        db.close()

    print()
    if FAILURES:
        print(f"RESULT: FAIL ({len(FAILURES)} failing): {', '.join(FAILURES)}")
        return 1
    print("RESULT: PASS — per-feed override STORE: feed_config_overrides table + ORM, resolver "
          "auto-loads the store (template ⊕ stored-overrides), bare feed = pure template, explicit "
          "overrides bypass the store, resolve_all folds once (P3-B1)")
    return 0


if __name__ == "__main__":
    sys.exit(main())

"""P3-A7/A8 acceptance — the config-templates admin API (CRUD + inheritance diff + effective view).

Exercises the endpoint functions directly with a db session (read endpoints open; write endpoints get
a stub admin): list (+counts), get (payload/chain/merged), the A8 inheritance diff, effective config
for a live feed, create/update (version bump)/delete (refused while referenced), and the cycle guard.
Seeds a throwaway ZZA7* class hierarchy; self-cleaning.

    docker compose -p pharmaci_staging run --rm --no-deps api python tests/test_config_templates_api.py
"""
from __future__ import annotations

import sys

from fastapi import HTTPException
from sqlalchemy import text

from app.entitlements import ALL
from app.api.config_templates import (
    TemplateCreate,
    TemplateUpdate,
    create_template,
    delete_template,
    effective_config,
    get_template,
    list_templates,
    template_diff,
    update_template,
    _would_cycle,
)
from app.database import SessionLocal
from app.models.config_template import ConfigTemplate

FAILURES: list[str] = []
_P, _C, _N = "ZZA7P", "ZZA7C", "ZZA7N"


def check(name: str, cond: bool, detail: str = "") -> None:
    print(f"  [{'PASS' if cond else 'FAIL'}] {name}" + (f"  ({detail})" if detail else ""))
    if not cond:
        FAILURES.append(name)


def _status(fn, *a, **k):
    try:
        fn(*a, **k)
        return None
    except HTTPException as e:
        return e.status_code


def main() -> int:
    db = SessionLocal()
    try:
        db.add(ConfigTemplate(class_key=_P, label="ZZ parent", payload={
            "filter_config": {"recency_hours": 24, "ai_relevance_enabled": True},
            "views": [{"name": "V1"}],
        }))
        db.add(ConfigTemplate(class_key=_C, parent_class_key=_P, label="ZZ child", payload={
            "filter_config": {"recency_hours": 48},
        }))
        db.commit()

        # ── list (+counts) ──
        items = {t.class_key: t for t in list_templates(db, ALL)}
        check("list includes seeded classes", _P in items and _C in items, str(sorted(items)))
        check("child_count on parent reflects the child", items[_P].child_count >= 1,
              str(items[_P].child_count))

        # ── get (chain + merged) ──
        detail = get_template(_C, db, ALL)
        check("get chain is root→leaf", detail.chain == [_P, _C], str(detail.chain))
        check("get merged folds child over parent (recency 48, ai inherited)",
              detail.merged_payload["filter_config"] == {"recency_hours": 48, "ai_relevance_enabled": True},
              str(detail.merged_payload.get("filter_config")))
        check("get merged inherits parent views",
              [v["name"] for v in detail.merged_payload["views"]] == ["V1"], "")

        # ── A8 diff ──
        diff = template_diff(_C, db)
        check("diff: filter_config changed vs parent",
              diff["kinds"]["filter_config"]["changed"] is True
              and diff["kinds"]["filter_config"]["parent"] == {"recency_hours": 24, "ai_relevance_enabled": True}
              and diff["kinds"]["filter_config"]["effective"] == {"recency_hours": 48, "ai_relevance_enabled": True}, "")
        check("diff: views unchanged vs parent",
              diff["kinds"]["views"]["changed"] is False, str(diff["kinds"]["views"]))

        # ── effective for a live feed (MASH inherits ci-default) ──
        eff = effective_config("MASH", db, ALL)
        check("effective(MASH) returns all kinds",
              set(eff) == set(diff["kinds"]), str(sorted(eff)))
        check("effective(no-class) raises 404",
              _status(effective_config, "ZZNOCLASS_API", db, ALL) == 404, "")

        # ── create / update (version bump) / delete-guard / cycle ──
        created = create_template(TemplateCreate(class_key=_N, label="ZZ new", parent_class_key=_P), db, _admin=None)
        check("create returns version 1", created.version == 1, str(created.version))
        check("create rejects unknown parent",
              _status(create_template, TemplateCreate(class_key="ZZA7X", label="x", parent_class_key="nope"), db, _admin=None) == 400, "")
        updated = update_template(_N, TemplateUpdate(label="ZZ new v2", payload={"views": [{"name": "W"}]}), db, _admin=None)
        check("update bumps version 1→2", updated.version == 2, str(updated.version))

        check("delete refused while referenced (parent has children)",
              _status(delete_template, _P, db, _admin=None) == 409, "")
        delete_template(_N, db, _admin=None)
        check("delete leaf succeeds", db.get(ConfigTemplate, _N) is None, "")

        check("cycle guard: making parent a child of its descendant is caught",
              _would_cycle(db, _P, _C) is True, "")
    finally:
        db.rollback()
        db.execute(text("DELETE FROM config_templates WHERE class_key IN (:a,:b,:c,:d)"),
                   {"a": _P, "b": _C, "c": _N, "d": "ZZA7X"})
        db.commit()
        db.close()

    print()
    if FAILURES:
        print(f"RESULT: FAIL ({len(FAILURES)} failing): {', '.join(FAILURES)}")
        return 1
    print("RESULT: PASS — config-templates API: list/get/diff/effective + create/update(version bump)/"
          "delete(referential guard) + cycle guard (P3-A7/A8)")
    return 0


if __name__ == "__main__":
    sys.exit(main())

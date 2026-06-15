"""P3-A5 acceptance — the resolver merged-payload cache (version-keyed, auto-invalidating).

With CONFIG_RESOLVER_CACHE on: a repeat _merged_payload for the same class is a cache HIT; bumping a
class's version (as a template write does) changes the chain signature so the next read MISSES and
recomputes; and a cached result equals the uncached one (deep-copied so a mutated resolve can't
corrupt the cache). Flag off = no caching (current behavior). Throwaway ZZ5* classes; self-cleaning.

    docker compose -p pharmaci_staging run --rm --no-deps api python tests/test_resolver_cache.py
"""
from __future__ import annotations

import sys

from sqlalchemy import text

from app import config_resolver as R
from app.config import settings
from app.config_resolver import _CACHE_STATS, _MERGED_CACHE, _merged_payload
from app.database import SessionLocal
from app.models.config_template import ConfigTemplate

FAILURES: list[str] = []
_CLS = "ZZ5-cache"


def check(name: str, cond: bool, detail: str = "") -> None:
    print(f"  [{'PASS' if cond else 'FAIL'}] {name}" + (f"  ({detail})" if detail else ""))
    if not cond:
        FAILURES.append(name)


def main() -> int:
    original = settings.config_resolver_cache
    db = SessionLocal()
    try:
        db.add(ConfigTemplate(class_key=_CLS, label="ZZ5", version=1, payload={
            "filter_config": {"recency_hours": 24}, "views": [{"name": "V"}],
        }))
        db.commit()

        # ── flag off: no caching, correct result ──
        settings.config_resolver_cache = False
        uncached = _merged_payload(db, _CLS)
        check("uncached merge is correct", uncached["filter_config"] == {"recency_hours": 24}, str(uncached))

        # ── flag on: miss then hit ──
        settings.config_resolver_cache = True
        _MERGED_CACHE.clear()
        _CACHE_STATS.update(hits=0, misses=0)
        first = _merged_payload(db, _CLS)
        second = _merged_payload(db, _CLS)
        check("first read misses, second hits", _CACHE_STATS == {"hits": 1, "misses": 1}, str(dict(_CACHE_STATS)))
        check("cached result equals uncached", first == uncached and second == uncached, "")
        check("cache returns a COPY (mutating a result can't corrupt the cache)",
              (second.__setitem__("filter_config", {"x": 1}), _merged_payload(db, _CLS)["filter_config"] == {"recency_hours": 24})[1],
              "")

        # ── version bump invalidates ──
        _CACHE_STATS.update(hits=0, misses=0)
        db.execute(text("UPDATE config_templates SET version = version + 1, "
                        "payload = '{\"filter_config\": {\"recency_hours\": 99}}'::jsonb WHERE class_key = :c"),
                   {"c": _CLS})
        db.commit()
        db.expire_all()
        after = _merged_payload(db, _CLS)
        check("version bump invalidates → fresh value (recency 99)",
              after["filter_config"] == {"recency_hours": 99} and _CACHE_STATS["misses"] == 1, str(after))
    finally:
        settings.config_resolver_cache = original
        _MERGED_CACHE.clear()
        db.execute(text("DELETE FROM config_templates WHERE class_key = :c"), {"c": _CLS})
        db.commit()
        db.close()

    print()
    if FAILURES:
        print(f"RESULT: FAIL ({len(FAILURES)} failing): {', '.join(FAILURES)}")
        return 1
    print("RESULT: PASS — resolver cache: miss→hit, version-bump auto-invalidation, copy-isolated, "
          "equal to uncached, flag-gated (P3-A5)")
    return 0


if __name__ == "__main__":
    sys.exit(main())

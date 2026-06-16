"""P2-A4 acceptance — _feed_keys_for_source reads the authoritative source_feeds plane.

Proves the source→feed read-switch is behavior-preserving: for EVERY source, the new
``_feed_keys_for_source(db, source)[0]`` equals the legacy ``_feed_key_for_source(source, cfg)``
(the A3 backfill seeded source_feeds 1:1 from the same bindings). Also covers the empty→legacy
fallback and the enabled-only filter. Self-cleaning (throwaway ``ZZ*`` keys).

    docker compose -p pharmaci_staging run --rm --no-deps api python tests/test_source_feeds_read.py
"""
from __future__ import annotations

import sys
import types
import uuid as _uuid

from sqlalchemy import select, text

from app.database import SessionLocal
from app.models.source import Source
from crawler.spiders.listing_spider import _feed_key_for_source, _feed_keys_for_source

FAILURES: list[str] = []
_KE, _KD = "ZZSFENABLED", "ZZSFDISABLED"


def check(name: str, cond: bool, detail: str = "") -> None:
    print(f"  [{'PASS' if cond else 'FAIL'}] {name}" + (f"  ({detail})" if detail else ""))
    if not cond:
        FAILURES.append(name)


def main() -> int:
    db = SessionLocal()
    try:
        # ── parity: new[0] == legacy for every real source ──
        sources = db.execute(select(Source)).scalars().all()
        mismatches = []
        for s in sources:
            cfg = s.scrapegraph_config or {}
            new = _feed_keys_for_source(db, s, cfg)
            old = _feed_key_for_source(s, cfg)
            new0 = new[0] if new else None
            if new0 != old:
                mismatches.append((str(s.id), new0, old))
        check(f"source_feeds read [0] == legacy for every source ({len(sources)} sources)",
              not mismatches, f"{len(mismatches)} mismatches e.g. {mismatches[:3]}")

        # ── empty → legacy fallback (a source with no source_feeds rows) ──
        fake = types.SimpleNamespace(
            id=_uuid.uuid4(), scrapegraph_config={"feed_key": "MASH"}, therapy_areas=None
        )
        fb = _feed_keys_for_source(db, fake, fake.scrapegraph_config)
        check("a source with no source_feeds rows falls back to the legacy key", fb == ["MASH"], str(fb))
        fake_none = types.SimpleNamespace(id=_uuid.uuid4(), scrapegraph_config={}, therapy_areas=None)
        check("legacy fallback yields [] when nothing resolves",
              _feed_keys_for_source(db, fake_none, {}) == [])

        # ── enabled-only filter (on a real source, with throwaway ZZ rows) ──
        real = sources[0] if sources else None
        if real is not None:
            try:
                db.execute(text(
                    "INSERT INTO therapy_areas (id, key, label) VALUES "
                    "(gen_random_uuid(), :ke, 'ZZ SF En'), (gen_random_uuid(), :kd, 'ZZ SF Dis') "
                    "ON CONFLICT (key) DO NOTHING"
                ), {"ke": _KE, "kd": _KD})
                db.execute(text(
                    "INSERT INTO source_feeds (id, source_id, feed_key, enabled) VALUES "
                    "(gen_random_uuid(), :sid, :ke, true), (gen_random_uuid(), :sid, :kd, false) "
                    "ON CONFLICT (source_id, feed_key) DO NOTHING"
                ), {"sid": str(real.id), "ke": _KE, "kd": _KD})
                db.commit()
                keys = _feed_keys_for_source(db, real, real.scrapegraph_config or {})
                check("an ENABLED source_feeds row is returned", _KE in keys, str(keys))
                check("a DISABLED source_feeds row is excluded", _KD not in keys, str(keys))
            finally:
                db.rollback()
                db.execute(text("DELETE FROM source_feeds WHERE feed_key IN (:ke, :kd)"), {"ke": _KE, "kd": _KD})
                db.execute(text("DELETE FROM therapy_areas WHERE key IN (:ke, :kd)"), {"ke": _KE, "kd": _KD})
                db.commit()
    finally:
        db.close()

    print()
    if FAILURES:
        print(f"RESULT: FAIL ({len(FAILURES)} failing): {', '.join(FAILURES)}")
        return 1
    print("RESULT: PASS — _feed_keys_for_source reads the authoritative source_feeds plane "
          "(parity with the legacy 1:1 binding; enabled-only; legacy fallback) — P2-A4")
    return 0


if __name__ == "__main__":
    sys.exit(main())

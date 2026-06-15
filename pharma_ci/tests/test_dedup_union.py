"""P2-D2 acceptance — the G26 dedup link-union + single-row re-DERIVE (app/dedup.py).

When a semantic duplicate is folded into its primary, the duplicate's ``article_feeds``
memberships must UNION onto the primary (the authoritative membership plane, P2) and the
primary's ``content_indications`` cache must be re-DERIVEd so the zero-diff invariant holds.
This validates the membership-critical helpers (``_union_feeds`` / ``_rederive_one``) + the
plane guard, with throwaway ``ZZ*`` keys + UUIDs so real corpus membership is never touched.
Self-cleaning. (The full ingest path mark_duplicate(...) is exercised live; the corpus-wide
re-cluster under the coordinator is scripts/backfill_dedup.py.)

    docker compose -p pharmaci_staging run --rm --no-deps api python tests/test_dedup_union.py
"""
from __future__ import annotations

import sys
import uuid as _uuid

from sqlalchemy import text

from app import membership
from app.database import SessionLocal
from app.dedup import _rederive_one, _union_feeds
from app.fleet_coordinator import assert_holds_plane

FAILURES: list[str] = []
_K1, _K2 = "ZZDUP1", "ZZDUP2"


def check(name: str, cond: bool, detail: str = "") -> None:
    print(f"  [{'PASS' if cond else 'FAIL'}] {name}" + (f"  ({detail})" if detail else ""))
    if not cond:
        FAILURES.append(name)


def main() -> int:
    db = SessionLocal()
    prim, dup = str(_uuid.uuid4()), str(_uuid.uuid4())
    try:
        try:
            # Throwaway registry keys (article_feeds.feed_key FKs therapy_areas.key).
            db.execute(text(
                "INSERT INTO therapy_areas (id, key, label) VALUES "
                "(gen_random_uuid(), :k1, 'ZZ Dup 1'), (gen_random_uuid(), :k2, 'ZZ Dup 2') "
                "ON CONFLICT (key) DO NOTHING"
            ), {"k1": _K1, "k2": _K2})
            # primary is a member of K1 only; the duplicate of K1 + K2.
            db.execute(text(
                "INSERT INTO article_feeds (id, article_id, feed_key, matched_by, routing_basis) VALUES "
                "(gen_random_uuid(), :p, :k1, 'content_scan', 'content_scan'),"
                "(gen_random_uuid(), :d, :k1, 'content_scan', 'content_scan'),"
                "(gen_random_uuid(), :d, :k2, 'content_scan', 'content_scan')"
            ), {"p": prim, "d": dup, "k1": _K1, "k2": _K2})
            # the primary's cache reflects its pre-fold membership ([K1]).
            db.execute(text(
                "INSERT INTO article_ai_analysis (id, article_id, created_at, indication_source, content_indications) "
                "VALUES (gen_random_uuid(), :p, now(), 'test', ARRAY[:k1])"
            ), {"p": prim, "k1": _K1})
            db.commit()

            # ── the guard: a plane-2 write is refused outside a coordinator run ──
            raised = False
            try:
                assert_holds_plane(db, "plane2_feeds")
            except RuntimeError:
                raised = True
            check("assert_holds_plane('plane2_feeds') raises outside acquire_planes", raised)

            # ── G26 link-union: the duplicate's feeds fold onto the primary ──
            added = _union_feeds(db, dup_id=dup, primary_id=prim)
            db.commit()
            check("union adds the feed the primary lacked (K2)", added == 1, f"added={added}")
            check("primary now a member of BOTH feeds (union)",
                  membership.feed_keys_for(db, prim) == [_K1, _K2],
                  str(membership.feed_keys_for(db, prim)))
            prov = db.execute(text(
                "SELECT matched_by FROM article_feeds WHERE article_id=:p AND feed_key=:k2"
            ), {"p": prim, "k2": _K2}).scalar_one()
            check("the folded row is provenance-stamped dedup_union", prov == "dedup_union", str(prov))
            # the duplicate keeps its own rows (the fold copies, never moves).
            check("the duplicate keeps its membership", set(membership.feed_keys_for(db, dup)) == {_K1, _K2})

            # idempotent: re-running adds nothing (ON CONFLICT).
            again = _union_feeds(db, dup_id=dup, primary_id=prim)
            db.commit()
            check("union is idempotent (0 added on re-run)", again == 0, f"added={again}")

            # ── single-row re-DERIVE: the primary's cache catches up to its plane ──
            _rederive_one(db, primary_id=prim)
            db.commit()
            ci = db.execute(text(
                "SELECT content_indications FROM article_ai_analysis WHERE article_id=:p"
            ), {"p": prim}).scalar_one()
            check("re-DERIVE updates the primary's content_indications cache",
                  list(ci) == [_K1, _K2], str(ci))
            # the zero-diff invariant for the primary: cache == authoritative membership.
            check("cache == authoritative membership after the fold (gate-consistent)",
                  list(ci) == membership.feed_keys_for(db, prim))
        finally:
            db.rollback()
            db.execute(text("DELETE FROM article_feeds WHERE feed_key IN (:k1, :k2)"), {"k1": _K1, "k2": _K2})
            db.execute(text("DELETE FROM article_ai_analysis WHERE article_id=:p"), {"p": prim})
            db.execute(text("DELETE FROM therapy_areas WHERE key IN (:k1, :k2)"), {"k1": _K1, "k2": _K2})
            db.commit()
    finally:
        db.close()

    print()
    if FAILURES:
        print(f"RESULT: FAIL ({len(FAILURES)} failing): {', '.join(FAILURES)}")
        return 1
    print("RESULT: PASS — G26 dedup link-union folds the duplicate's membership onto the "
          "primary + re-DERIVEs its cache (P2-D2); plane guard holds")
    return 0


if __name__ == "__main__":
    sys.exit(main())

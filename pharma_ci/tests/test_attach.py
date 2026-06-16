"""P2-B3 (helper skeleton) acceptance — membership.attach_article_to_feeds.

The shared N:M write helper (one Article → N feeds) used by all ingestion paths in B4 / the
keyword_rule expansion. Validates it is INSERT-only, idempotent, FK-safe, writes per-feed
provenance, and NEVER disturbs an existing cohort (ON CONFLICT no-op preserves the first row's
routing_basis — so it coexists with the content_scan PROMOTE). Throwaway ``ZZ*`` keys; self-cleaning.

    docker compose -p pharmaci_staging run --rm --no-deps api python tests/test_attach.py
"""
from __future__ import annotations

import sys
import uuid as _uuid

from sqlalchemy import text

from app import membership
from app.database import SessionLocal

FAILURES: list[str] = []
_K1, _K2 = "ZZATT1", "ZZATT2"


def check(name: str, cond: bool, detail: str = "") -> None:
    print(f"  [{'PASS' if cond else 'FAIL'}] {name}" + (f"  ({detail})" if detail else ""))
    if not cond:
        FAILURES.append(name)


def main() -> int:
    db = SessionLocal()
    art = str(_uuid.uuid4())
    rule = str(_uuid.uuid4())
    try:
        try:
            db.execute(text(
                "INSERT INTO therapy_areas (id, key, label) VALUES "
                "(gen_random_uuid(), :k1, 'ZZ Att 1'), (gen_random_uuid(), :k2, 'ZZ Att 2') "
                "ON CONFLICT (key) DO NOTHING"
            ), {"k1": _K1, "k2": _K2})
            db.commit()

            # attach to two registry feeds + one non-registry key (must be FK-dropped)
            n = membership.attach_article_to_feeds(db, art, [
                {"feed_key": _K1, "routing_basis": "keyword_rule", "matched_rule_id": rule,
                 "keyword_priority": "high", "keyword_group": 3},
                {"feed_key": _K2, "routing_basis": "source_crawl"},
                {"feed_key": "ZZNOTREG", "routing_basis": "keyword_rule"},
            ])
            db.commit()
            check("attach inserts only FK-valid feeds (non-registry dropped)", n == 2, f"n={n}")
            check("article is now a member of both registry feeds",
                  membership.feed_keys_for(db, art) == [_K1, _K2],
                  str(membership.feed_keys_for(db, art)))

            row = db.execute(text(
                "SELECT routing_basis, matched_rule_id::text, keyword_priority, keyword_group "
                "FROM article_feeds WHERE article_id=:a AND feed_key=:k"
            ), {"a": art, "k": _K1}).mappings().one()
            check("per-feed provenance is written (basis/rule/priority/group)",
                  row["routing_basis"] == "keyword_rule" and row["matched_rule_id"] == rule
                  and row["keyword_priority"] == "high" and row["keyword_group"] == 3, dict(row))

            # idempotent: a second attach inserts nothing (ON CONFLICT)
            n2 = membership.attach_article_to_feeds(db, art, [
                {"feed_key": _K1, "routing_basis": "keyword_rule"},
                {"feed_key": _K2, "routing_basis": "source_crawl"},
            ])
            db.commit()
            check("attach is idempotent (0 inserted on re-run)", n2 == 0, f"n2={n2}")

            # INSERT-only / no-disturb: a content_scan row for a new key is NOT overwritten by a
            # later keyword_rule attach (ON CONFLICT preserves the first row's basis).
            art2 = str(_uuid.uuid4())
            membership.promote_article_feeds(db, art2, [_K1])   # writes a content_scan ZZATT1 row
            db.commit()
            n3 = membership.attach_article_to_feeds(db, art2, [
                {"feed_key": _K1, "routing_basis": "keyword_rule"},
            ])
            db.commit()
            basis = db.execute(text(
                "SELECT routing_basis FROM article_feeds WHERE article_id=:a AND feed_key=:k"
            ), {"a": art2, "k": _K1}).scalar_one()
            check("attach does not disturb an existing content_scan row (INSERT-only)",
                  n3 == 0 and basis == "content_scan", f"n3={n3} basis={basis}")
        finally:
            db.rollback()
            db.execute(text("DELETE FROM article_feeds WHERE feed_key IN (:k1, :k2)"), {"k1": _K1, "k2": _K2})
            db.execute(text("DELETE FROM therapy_areas WHERE key IN (:k1, :k2)"), {"k1": _K1, "k2": _K2})
            db.commit()
    finally:
        db.close()

    print()
    if FAILURES:
        print(f"RESULT: FAIL ({len(FAILURES)} failing): {', '.join(FAILURES)}")
        return 1
    print("RESULT: PASS — attach_article_to_feeds: INSERT-only, idempotent, FK-safe, per-feed "
          "provenance, never disturbs another cohort (P2-B3 helper)")
    return 0


if __name__ == "__main__":
    sys.exit(main())

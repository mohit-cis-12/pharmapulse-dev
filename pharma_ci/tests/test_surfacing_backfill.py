"""P2-B4a acceptance — backfill_surfacing_feeds (the membership-expansion prerequisite).

Before INGEST_NM_EXPAND flips, the existing corpus's article_feeds holds ONLY content_scan rows,
so flipping the readers (JOIN article_feeds) would make any article whose SURFACING feed
(Article.feed_key) ∉ content_indications VANISH from its surfacing feed. backfill_surfacing_feeds
writes each existing article's surfacing feed as a keyword_rule article_feeds row so it appears in
BOTH its surfacing and content feeds after the flip.

Proves, on THROWAWAY data only (scoped via article_ids so the LIVE corpus + zero-diff gate are
never touched): the coordinator guard; that a DIVERGENT surfacing feed gets a keyword_rule row with
matched_by='surfacing_backfill' carrying the article's scalar priority/group; that it is
NON-DESTRUCTIVE (a surfacing feed that already == a content feed stays content_scan, no row added);
FK-safety (a non-registry surfacing key is dropped); and idempotency. Self-cleaning.

    docker compose -p pharmaci_staging run --rm --no-deps api python tests/test_surfacing_backfill.py
"""
from __future__ import annotations

import sys
import uuid as _uuid
from datetime import datetime, timezone

from sqlalchemy import text

from app import membership
from app.backfill import backfill_surfacing_feeds
from app.database import SessionLocal
from app.fleet_coordinator import assert_holds_plane

FAILURES: list[str] = []
SURF, CONT = "ZBSURF", "ZBCONT"
NOTREG = "ZBNOTREG"   # deliberately NOT seeded into therapy_areas -> must be FK-dropped


def check(name: str, cond: bool, detail: str = "") -> None:
    print(f"  [{'PASS' if cond else 'FAIL'}] {name}" + (f"  ({detail})" if detail else ""))
    if not cond:
        FAILURES.append(name)


def _basis(db, art, fk):
    return db.execute(text(
        "SELECT routing_basis FROM article_feeds WHERE article_id=:a AND feed_key=:k"
    ), {"a": art, "k": fk}).scalar_one_or_none()


def _mk_article(db, art, fk, priority=None, group=None) -> None:
    db.execute(text(
        "INSERT INTO articles (id, url, title, scraped_at, language, status, feed_key, "
        "  keyword_priority, keyword_group) "
        "VALUES (:a, :u, 'ZB surfacing test', :ts, 'en', 'processed', :fk, :kp, :kg)"
    ), {"a": art, "u": f"http://zbsurf.example/{art}", "ts": datetime.now(timezone.utc),
        "fk": fk, "kp": priority, "kg": group})


def main() -> int:
    db = SessionLocal()
    art1, art2, art3 = str(_uuid.uuid4()), str(_uuid.uuid4()), str(_uuid.uuid4())
    ids = [art1, art2, art3]
    try:
        try:
            # the K3.01 guard: the plane write is refused outside a coordinated run
            raised = False
            try:
                assert_holds_plane(db, "plane2_feeds")
            except RuntimeError:
                raised = True
            check("assert_holds_plane('plane2_feeds') raises outside acquire_planes", raised)

            db.execute(text(
                "INSERT INTO therapy_areas (id, key, label) VALUES "
                "(gen_random_uuid(), :s, 'ZB Surf'), (gen_random_uuid(), :c, 'ZB Cont') "
                "ON CONFLICT (key) DO NOTHING"
            ), {"s": SURF, "c": CONT})
            # art1: surfacing=SURF, content=CONT (DIVERGENT) -> backfill ADDS a keyword_rule SURF row
            _mk_article(db, art1, SURF, priority="high", group=2)
            # art2: surfacing=CONT == its content feed -> NON-DESTRUCTIVE: no row added (stays content_scan)
            _mk_article(db, art2, CONT)
            # art3: surfacing=NOTREG (not in registry) -> FK-dropped
            _mk_article(db, art3, NOTREG)
            db.commit()
            # seed the content_scan (content membership) rows as the enrich PROMOTE would
            membership.promote_article_feeds(db, art1, [CONT])
            membership.promote_article_feeds(db, art2, [CONT])
            db.commit()

            # ── run the backfill, SCOPED to our throwaway ids (live corpus untouched) ──
            r1 = backfill_surfacing_feeds(db, article_ids=ids, requested_by="test_surfacing_backfill")
            check("backfill completed (status=done)", r1.get("status") == "done", str(r1))
            check("backfill inserted exactly 1 row (only the divergent SURF for art1)",
                  r1.get("rows") == 1, str(r1))

            # art1: now a member of BOTH content (CONT) and surfacing (SURF)
            check("art1 is now a member of surfacing ∪ content",
                  membership.feed_keys_for(db, art1) == sorted({SURF, CONT}),
                  str(membership.feed_keys_for(db, art1)))
            row = db.execute(text(
                "SELECT routing_basis, matched_by, keyword_priority, keyword_group "
                "FROM article_feeds WHERE article_id=:a AND feed_key=:k"
            ), {"a": art1, "k": SURF}).mappings().one()
            check("art1 SURF row is keyword_rule, matched_by='surfacing_backfill', carries priority/group",
                  row["routing_basis"] == "keyword_rule" and row["matched_by"] == "surfacing_backfill"
                  and row["keyword_priority"] == "high" and row["keyword_group"] == 2, dict(row))
            check("art1 CONT row is UNTOUCHED (still content_scan)",
                  _basis(db, art1, CONT) == "content_scan", str(_basis(db, art1, CONT)))

            # art2: surfacing == content -> NON-DESTRUCTIVE, no keyword_rule row, stays content_scan
            check("art2 (surfacing==content) keeps its single content_scan row, no keyword_rule added",
                  membership.feed_keys_for(db, art2) == [CONT]
                  and _basis(db, art2, CONT) == "content_scan",
                  f"keys={membership.feed_keys_for(db, art2)} basis={_basis(db, art2, CONT)}")

            # art3: non-registry surfacing key FK-dropped
            check("art3 (non-registry surfacing key) gets NO row (FK-safe)",
                  membership.feed_keys_for(db, art3) == [], str(membership.feed_keys_for(db, art3)))

            # idempotent: a second scoped run inserts nothing
            r2 = backfill_surfacing_feeds(db, article_ids=ids, requested_by="test_surfacing_backfill")
            check("re-run is idempotent (0 new rows)", r2.get("rows") == 0, str(r2))
        finally:
            db.rollback()
            db.execute(text("DELETE FROM article_feeds WHERE article_id = ANY(CAST(:ids AS uuid[]))"),
                       {"ids": ids})
            db.execute(text("DELETE FROM articles WHERE id = ANY(CAST(:ids AS uuid[]))"), {"ids": ids})
            db.execute(text("DELETE FROM therapy_areas WHERE key IN (:s, :c)"), {"s": SURF, "c": CONT})
            db.commit()
    finally:
        db.close()

    print()
    if FAILURES:
        print(f"RESULT: FAIL ({len(FAILURES)} failing): {', '.join(FAILURES)}")
        return 1
    print("RESULT: PASS — backfill_surfacing_feeds writes the divergent surfacing feed as a "
          "keyword_rule row (provenance carried), is non-destructive to content_scan rows, FK-safe, "
          "idempotent, coordinator-guarded (P2-B4a expansion prerequisite)")
    return 0


if __name__ == "__main__":
    sys.exit(main())

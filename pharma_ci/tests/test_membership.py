"""P2-A1 acceptance — the article_feeds ORM model + read-path (app/membership.py).

Validates the read accessors over the AUTHORITATIVE membership plane against real
articles, using a throwaway feed key (``ZZMEMTEST*``) so real MASH/AUD/ALD counts are
never touched. Self-cleaning. (The PROMOTE/DERIVE writers land in build-order 2.4/2.5;
this only proves the read-path.)

    docker compose -p pharmaci_staging run --rm --no-deps api python tests/test_membership.py
"""
from __future__ import annotations

import sys

from sqlalchemy import text

from app import membership
from app.database import SessionLocal
from app.models.article_feed import ArticleFeed

FAILURES: list[str] = []
_K1, _K2 = "ZZMEMTEST", "ZZMEMTEST2"


def check(name: str, cond: bool, detail: str = "") -> None:
    print(f"  [{'PASS' if cond else 'FAIL'}] {name}" + (f"  ({detail})" if detail else ""))
    if not cond:
        FAILURES.append(name)


def main() -> int:
    db = SessionLocal()
    try:
        arts = db.execute(text("SELECT id FROM articles ORDER BY created_at LIMIT 2")).scalars().all()
        if len(arts) < 2:
            print("RESULT: SKIP — need >=2 articles in the corpus to exercise membership")
            return 0
        a0, a1 = str(arts[0]), str(arts[1])
        try:
            # article_feeds.feed_key FKs therapy_areas.key — create two throwaway draft TAs
            # so membership never touches a real indication's feed.
            db.execute(text(
                "INSERT INTO therapy_areas (id, key, label) VALUES "
                "(gen_random_uuid(), :k1, 'ZZ Mem Test'), (gen_random_uuid(), :k2, 'ZZ Mem Test 2') "
                "ON CONFLICT (key) DO NOTHING"
            ), {"k1": _K1, "k2": _K2})
            db.commit()
            # a0 is a member of two feeds (K1, K2); a1 of one (K1).
            db.add_all([
                ArticleFeed(article_id=a0, feed_key=_K1, routing_basis="test"),
                ArticleFeed(article_id=a0, feed_key=_K2, routing_basis="test"),
                ArticleFeed(article_id=a1, feed_key=_K1, routing_basis="test"),
            ])
            db.commit()

            k_a0 = membership.feed_keys_for(db, a0)
            check("feed_keys_for returns an article's distinct feeds, sorted",
                  k_a0 == [_K1, _K2], str(k_a0))
            k_a1 = membership.feed_keys_for(db, a1)
            check("feed_keys_for returns a single-feed article's one feed", k_a1 == [_K1], str(k_a1))

            check("member_count counts distinct member articles of a feed",
                  membership.member_count(db, _K1) == 2, str(membership.member_count(db, _K1)))
            check("member_count for a single-article feed", membership.member_count(db, _K2) == 1,
                  str(membership.member_count(db, _K2)))

            ids = {str(x) for x in membership.member_article_ids(db, _K1)}
            check("member_article_ids returns the distinct member articles", ids == {a0, a1}, str(ids))

            check("an unknown feed has no members (empty, not an error)",
                  membership.member_count(db, "ZZNOPE") == 0 and membership.feed_keys_for(db, "00000000-0000-0000-0000-000000000000") == [])
        finally:
            db.rollback()   # clear any pending-rollback state so cleanup always runs
            db.execute(text("DELETE FROM article_feeds WHERE feed_key IN (:k1, :k2)"), {"k1": _K1, "k2": _K2})
            db.execute(text("DELETE FROM therapy_areas WHERE key IN (:k1, :k2)"), {"k1": _K1, "k2": _K2})
            db.commit()
    finally:
        db.close()

    print()
    if FAILURES:
        print(f"RESULT: FAIL ({len(FAILURES)} failing): {', '.join(FAILURES)}")
        return 1
    print("RESULT: PASS — article_feeds ORM model + membership read-path (P2-A1) acceptance holds")
    return 0


if __name__ == "__main__":
    sys.exit(main())

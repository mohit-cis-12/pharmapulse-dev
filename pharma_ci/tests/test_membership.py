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
from app.models.trial_indication import TrialIndication

FAILURES: list[str] = []
_K1, _K2 = "ZZMEMTEST", "ZZMEMTEST2"
_N1, _N2 = "ZZNCTMEM1", "ZZNCTMEM2"


def check(name: str, cond: bool, detail: str = "") -> None:
    print(f"  [{'PASS' if cond else 'FAIL'}] {name}" + (f"  ({detail})" if detail else ""))
    if not cond:
        FAILURES.append(name)


def main() -> int:
    db = SessionLocal()
    try:
        import uuid as _uuid
        # Throwaway article ids — article_feeds.article_id has no FK, so this isolates the
        # read from the corpus's real (backfilled) memberships and is fully self-cleaning.
        a0, a1 = str(_uuid.uuid4()), str(_uuid.uuid4())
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

            # ── trial membership (P2-A7) — trial_indications has no FKs (logical refs) ──
            db.add_all([
                TrialIndication(nct_id=_N1, indication="ZZTI_A", source="test"),
                TrialIndication(nct_id=_N1, indication="ZZTI_B", source="test"),
                TrialIndication(nct_id=_N2, indication="ZZTI_A", source="test"),
            ])
            db.commit()
            check("indications_for_trial returns a trial's distinct indications, sorted",
                  membership.indications_for_trial(db, _N1) == ["ZZTI_A", "ZZTI_B"],
                  str(membership.indications_for_trial(db, _N1)))
            check("indications_for_trial for a single-indication trial",
                  membership.indications_for_trial(db, _N2) == ["ZZTI_A"])
            tn = set(membership.trial_ncts_in_indication(db, "ZZTI_A"))
            check("trial_ncts_in_indication returns the member trials", tn == {_N1, _N2}, str(tn))
            check("a trial with no membership returns []",
                  membership.indications_for_trial(db, "ZZNCTNOPE") == [])

            # ── PROMOTE (P2-2.4) — single-row content-derived membership write ──
            import uuid as _uuid
            paid = str(_uuid.uuid4())   # article_feeds.article_id has no FK → throwaway ok
            n = membership.promote_article_feeds(db, paid, [_K1, _K2, "ZZNOTAREGKEY"])
            db.commit()
            check("promote writes FK-valid content_scan rows (drops the non-registry key)",
                  n == 2 and set(membership.feed_keys_for(db, paid)) == {_K1, _K2}, f"n={n}")
            membership.promote_article_feeds(db, paid, [_K1])
            db.commit()
            check("re-promote replaces the content_scan membership (sync)",
                  membership.feed_keys_for(db, paid) == [_K1])
            membership.promote_article_feeds(db, paid, [])
            db.commit()
            check("empty promote clears the content_scan membership",
                  membership.feed_keys_for(db, paid) == [])
        finally:
            db.rollback()   # clear any pending-rollback state so cleanup always runs
            db.execute(text("DELETE FROM article_feeds WHERE feed_key IN (:k1, :k2)"), {"k1": _K1, "k2": _K2})
            db.execute(text("DELETE FROM therapy_areas WHERE key IN (:k1, :k2)"), {"k1": _K1, "k2": _K2})
            db.execute(text("DELETE FROM trial_indications WHERE nct_id IN (:n1, :n2)"), {"n1": _N1, "n2": _N2})
            db.commit()
    finally:
        db.close()

    print()
    if FAILURES:
        print(f"RESULT: FAIL ({len(FAILURES)} failing): {', '.join(FAILURES)}")
        return 1
    print("RESULT: PASS — article_feeds (P2-A1) + trial_indications (P2-A7) ORM models + "
          "membership read-path acceptance holds")
    return 0


if __name__ == "__main__":
    sys.exit(main())

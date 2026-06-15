"""P2-B3 (membership expansion) acceptance — crawl attach + enrich PROMOTE/DERIVE union.

Proves the end-to-end membership semantics the B4 flip turns on (here exercised directly, flag
state irrelevant — the helpers themselves are what B3 wires in): an article that SURFACES from a
keyword feed at crawl, then gets a DIFFERENT content-scan guess at enrich, ends up a member of the
UNION of both (decision B = FULL article_feeds membership). Concretely:

  1. CRAWL: attach_article_to_feeds writes keyword_rule rows for the surfacing feeds {SURF, BOTH}.
  2. ENRICH (exact enrich_tasks ingest sequence): the content-scan guess is {CONT, BOTH};
     promote_article_feeds DELETEs only content_scan rows and INSERTs content_scan for {CONT, BOTH}
     (BOTH already has a keyword_rule row -> ON CONFLICT keeps it keyword_rule); then the DERIVE
     sets content_indications = feed_keys_for() = the FULL plane membership.

Asserts content_indications == feed_keys_for == surfacing ∪ content; that the PROMOTE's
content_scan DELETE LEAVES the keyword_rule surfacing rows (SURF survives though it is NOT in the
content guess — the surfacing≠content divergence the expansion preserves); and that re-enrich is
stable (re-PROMOTE never drops the surfacing membership). Throwaway ``ZX*`` keys; self-cleaning.

    docker compose -p pharmaci_staging run --rm --no-deps api python tests/test_expand_membership.py
"""
from __future__ import annotations

import sys
import uuid as _uuid
from datetime import datetime, timezone

from sqlalchemy import text

from app.database import SessionLocal
from app.membership import attach_article_to_feeds, feed_keys_for, promote_article_feeds

FAILURES: list[str] = []
SURF, CONT, BOTH = "ZXSURF", "ZXCONT", "ZXBOTH"   # surfacing-only / content-only / both
_UNION = sorted({SURF, CONT, BOTH})


def check(name: str, cond: bool, detail: str = "") -> None:
    print(f"  [{'PASS' if cond else 'FAIL'}] {name}" + (f"  ({detail})" if detail else ""))
    if not cond:
        FAILURES.append(name)


def _basis_map(db, art) -> dict:
    rows = db.execute(text(
        "SELECT feed_key, routing_basis FROM article_feeds WHERE article_id=:a"
    ), {"a": art}).all()
    return {fk: rb for fk, rb in rows}


def main() -> int:
    db = SessionLocal()
    art = str(_uuid.uuid4())
    rule = str(_uuid.uuid4())
    try:
        try:
            db.execute(text(
                "INSERT INTO therapy_areas (id, key, label) VALUES "
                "(gen_random_uuid(), :s, 'ZX Surf'), (gen_random_uuid(), :c, 'ZX Cont'), "
                "(gen_random_uuid(), :b, 'ZX Both') ON CONFLICT (key) DO NOTHING"
            ), {"s": SURF, "c": CONT, "b": BOTH})
            # A real article + AIAnalysis row so we can assert the actual content_indications cache.
            db.execute(text(
                "INSERT INTO articles (id, url, title, scraped_at, language, status, feed_key) "
                "VALUES (:a, :u, 'ZX expand test', :ts, 'en', 'processed', :fk)"
            ), {"a": art, "u": f"http://zxexp.example/{art}", "ts": datetime.now(timezone.utc),
                "fk": SURF})   # scalar surfacing feed (the winner), as a real crawl would stamp
            db.execute(text(
                "INSERT INTO article_ai_analysis (id, article_id) VALUES (gen_random_uuid(), :a)"
            ), {"a": art})
            db.commit()

            # ── 1. CRAWL: attach the surfacing feeds as keyword_rule rows ──
            attach_article_to_feeds(db, art, [
                {"feed_key": SURF, "routing_basis": "keyword_rule", "matched_rule_id": rule},
                {"feed_key": BOTH, "routing_basis": "keyword_rule", "matched_rule_id": rule},
            ])
            db.commit()
            check("after crawl: member of the surfacing feeds only",
                  feed_keys_for(db, art) == sorted({SURF, BOTH}), str(feed_keys_for(db, art)))

            # ── 2. ENRICH: the content-scan guess differs (CONT, BOTH); run the exact ingest
            # sequence from workers/enrich_tasks.py (PROMOTE then DERIVE). ──
            content_guess = [CONT, BOTH]
            promote_article_feeds(db, art, content_guess)
            derived = feed_keys_for(db, art)
            db.execute(text(
                "UPDATE article_ai_analysis SET content_indications = CAST(:ci AS text[]) "
                "WHERE article_id=:a"
            ), {"ci": derived, "a": art})
            db.commit()

            ci = db.execute(text(
                "SELECT content_indications FROM article_ai_analysis WHERE article_id=:a"
            ), {"a": art}).scalar_one()

            check("DERIVE unions surfacing ∪ content (decision B = FULL membership)",
                  derived == _UNION, f"derived={derived} expected={_UNION}")
            check("content_indications cache == feed_keys_for == surfacing ∪ content",
                  list(ci) == derived == _UNION, f"ci={ci} derived={derived}")

            basis = _basis_map(db, art)
            check("PROMOTE's content_scan DELETE LEAVES the keyword_rule surfacing row (SURF survives)",
                  basis.get(SURF) == "keyword_rule", f"SURF basis={basis.get(SURF)}")
            check("CONT (content-only) is a content_scan row",
                  basis.get(CONT) == "content_scan", f"CONT basis={basis.get(CONT)}")
            check("BOTH stays keyword_rule (attach won the ON CONFLICT; PROMOTE did not overwrite)",
                  basis.get(BOTH) == "keyword_rule", f"BOTH basis={basis.get(BOTH)}")
            check("surfacing≠content divergence preserved: SURF ∈ membership but ∉ the content guess",
                  SURF in derived and SURF not in content_guess, f"SURF in derived={SURF in derived}")

            # ── 3. RE-ENRICH stability: re-PROMOTE with the same content guess must not drop the
            # surfacing membership (content_scan churns; keyword_rule rows are untouched). ──
            promote_article_feeds(db, art, content_guess)
            db.commit()
            check("re-enrich is stable: feed_keys_for unchanged (surfacing membership never dropped)",
                  feed_keys_for(db, art) == _UNION, str(feed_keys_for(db, art)))
        finally:
            db.rollback()
            db.execute(text("DELETE FROM article_feeds WHERE article_id=:a"), {"a": art})
            db.execute(text("DELETE FROM article_ai_analysis WHERE article_id=:a"), {"a": art})
            db.execute(text("DELETE FROM articles WHERE id=:a"), {"a": art})
            db.execute(text("DELETE FROM therapy_areas WHERE key IN (:s, :c, :b)"),
                       {"s": SURF, "c": CONT, "b": BOTH})
            db.commit()
    finally:
        db.close()

    print()
    if FAILURES:
        print(f"RESULT: FAIL ({len(FAILURES)} failing): {', '.join(FAILURES)}")
        return 1
    print("RESULT: PASS — crawl keyword_rule attach + enrich PROMOTE/DERIVE yields content_indications "
          "== feed_keys_for == surfacing ∪ content; PROMOTE's content_scan DELETE leaves the surfacing "
          "rows; re-enrich is stable (P2-B3 expansion semantics)")
    return 0


if __name__ == "__main__":
    sys.exit(main())

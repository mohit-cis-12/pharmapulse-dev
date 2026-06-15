"""P2 expansion B4-pre2 step 2 — article_feeds.is_content maintenance by PROMOTE/attach.

is_content is the content-vs-surfacing discriminator: feed_keys_for is the FULL membership
(content ∪ surfacing); the about-ness readers (S012 landscape buzz etc.) need the CONTENT subset =
rows WHERE is_content. Proves PROMOTE maintains it correctly across the hard cases that a single
routing_basis cannot encode:
  - a feed that is BOTH surfacing (attached keyword_rule) AND content (PROMOTE) -> is_content=true,
    routing_basis STAYS keyword_rule (the case that breaks a content_scan-subset reader);
  - a surfacing-only feed -> is_content=false (S012 correctly excludes it);
  - re-enrich narrowing -> a no-longer-content feed is demoted (surfacing row kept; content-only
    row deleted);
  - off-topic re-enrich (PROMOTE []) -> all content demoted, content_scan rows deleted, surfacing kept;
  - BEHAVIOR-NEUTRAL: with no surfacing rows (today/flag-off) PROMOTE's net content_scan set == the
    old delete-reinsert, all is_content=true.
Throwaway ``ZC*`` keys + bare article ids (article_feeds.article_id is a logical ref). Self-cleaning.

    docker compose -p pharmaci_staging run --rm --no-deps api python tests/test_is_content.py
"""
from __future__ import annotations

import sys
import uuid as _uuid

from sqlalchemy import text

from app import membership
from app.database import SessionLocal

FAILURES: list[str] = []
CC, CS, CB = "ZCC1", "ZCS1", "ZCB1"   # content-only / surfacing-only / both


def check(name: str, cond: bool, detail: str = "") -> None:
    print(f"  [{'PASS' if cond else 'FAIL'}] {name}" + (f"  ({detail})" if detail else ""))
    if not cond:
        FAILURES.append(name)


def _content_keys(db, art) -> list[str]:
    rows = db.execute(text(
        "SELECT feed_key FROM article_feeds WHERE article_id=:a AND is_content"
    ), {"a": art}).scalars().all()
    return sorted(rows)


def _basis(db, art, fk):
    return db.execute(text(
        "SELECT routing_basis FROM article_feeds WHERE article_id=:a AND feed_key=:k"
    ), {"a": art, "k": fk}).scalar_one_or_none()


def main() -> int:
    db = SessionLocal()
    art, art2 = str(_uuid.uuid4()), str(_uuid.uuid4())
    try:
        try:
            db.execute(text(
                "INSERT INTO therapy_areas (id, key, label) VALUES "
                "(gen_random_uuid(), :cc, 'ZC Content'), (gen_random_uuid(), :cs, 'ZC Surf'), "
                "(gen_random_uuid(), :cb, 'ZC Both') ON CONFLICT (key) DO NOTHING"
            ), {"cc": CC, "cs": CS, "cb": CB})
            db.commit()

            # ── CRAWL: attach surfacing feeds (CS surfacing-only, CB will also be content) ──
            membership.attach_article_to_feeds(db, art, [
                {"feed_key": CS, "routing_basis": "keyword_rule"},
                {"feed_key": CB, "routing_basis": "keyword_rule"},
            ])
            db.commit()
            check("attach writes surfacing rows with is_content=false",
                  _content_keys(db, art) == [], str(_content_keys(db, art)))

            # ── ENRICH PROMOTE: content scan = {CC (content-only), CB (both)} ──
            membership.promote_article_feeds(db, art, [CC, CB])
            db.commit()
            check("feed_keys_for = FULL membership (surfacing ∪ content), unchanged by is_content",
                  membership.feed_keys_for(db, art) == sorted({CC, CS, CB}),
                  str(membership.feed_keys_for(db, art)))
            check("about-ness (is_content) = content only — EXCLUDES surfacing-only CS",
                  _content_keys(db, art) == sorted({CC, CB}), str(_content_keys(db, art)))
            check("the BOTH feed CB stays routing_basis='keyword_rule' but is now is_content=true",
                  _basis(db, art, CB) == "keyword_rule" and CB in _content_keys(db, art),
                  f"basis={_basis(db, art, CB)}")
            check("surfacing-only CS is routing_basis='keyword_rule', is_content=false",
                  _basis(db, art, CS) == "keyword_rule" and CS not in _content_keys(db, art), "")
            # the about-ness accessors return exactly the is_content subset (vs feed_keys_for = full)
            check("content_feed_keys_for == the is_content subset (about-ness accessor)",
                  membership.content_feed_keys_for(db, art) == _content_keys(db, art)
                  and membership.content_feed_keys_for(db, art) == sorted({CC, CB}),
                  str(membership.content_feed_keys_for(db, art)))
            check("content_feed_keys_bulk matches the per-article accessor",
                  membership.content_feed_keys_bulk(db, [art]).get(art, []) == sorted({CC, CB}),
                  str(membership.content_feed_keys_bulk(db, [art])))

            # ── RE-ENRICH narrowing: content scan now = {CC} (CB no longer content) ──
            membership.promote_article_feeds(db, art, [CC])
            db.commit()
            check("re-enrich: CB demoted from content but KEPT as surfacing member (full unchanged)",
                  membership.feed_keys_for(db, art) == sorted({CC, CS, CB})
                  and _content_keys(db, art) == [CC],
                  f"full={membership.feed_keys_for(db, art)} content={_content_keys(db, art)}")

            # ── OFF-TOPIC re-enrich: content scan = [] ──
            membership.promote_article_feeds(db, art, [])
            db.commit()
            check("off-topic: content_scan row (CC) DELETED, surfacing rows kept, about-ness empty",
                  membership.feed_keys_for(db, art) == sorted({CS, CB})
                  and _content_keys(db, art) == [],
                  f"full={membership.feed_keys_for(db, art)} content={_content_keys(db, art)}")

            # ── BEHAVIOR-NEUTRAL: no surfacing rows -> net == old delete-reinsert, all is_content ──
            membership.promote_article_feeds(db, art2, [CC, CB])
            db.commit()
            check("no-surfacing PROMOTE: content_scan rows == keys, all is_content=true (== old behavior)",
                  membership.feed_keys_for(db, art2) == sorted({CC, CB})
                  and _content_keys(db, art2) == sorted({CC, CB})
                  and _basis(db, art2, CC) == "content_scan",
                  f"full={membership.feed_keys_for(db, art2)} content={_content_keys(db, art2)}")
            membership.promote_article_feeds(db, art2, [CC])
            db.commit()
            check("no-surfacing re-enrich narrows by DELETE (CB gone entirely, == old)",
                  membership.feed_keys_for(db, art2) == [CC], str(membership.feed_keys_for(db, art2)))
        finally:
            db.rollback()
            for a in (art, art2):
                db.execute(text("DELETE FROM article_feeds WHERE article_id=:a"), {"a": a})
            db.execute(text("DELETE FROM therapy_areas WHERE key IN (:cc,:cs,:cb)"),
                       {"cc": CC, "cs": CS, "cb": CB})
            db.commit()
    finally:
        db.close()

    print()
    if FAILURES:
        print(f"RESULT: FAIL ({len(FAILURES)} failing): {', '.join(FAILURES)}")
        return 1
    print("RESULT: PASS — PROMOTE maintains is_content: a both-feed becomes content (basis stays "
          "keyword_rule), surfacing-only stays excluded, re-enrich demotes/deletes correctly, and "
          "the no-surfacing path is byte-identical to the old delete-reinsert (P2-B4-pre2 step 2)")
    return 0


if __name__ == "__main__":
    sys.exit(main())

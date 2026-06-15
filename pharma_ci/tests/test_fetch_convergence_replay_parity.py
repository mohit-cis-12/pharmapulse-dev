"""P2-B1 acceptance — fetch_all_feeds replay-parity vs the legacy 3-pull path.

Proves the converged single-pull fetch is behavior-preserving: run the OLD per-feed path
(fetch_publisher_feed × 3, in Beat order) and the NEW fetch_all_feeds() over the SAME frozen
FreshRSS entries, and assert (1) identical (url_hash, feed_key) Article set — incl. the
load-bearing multi-feed entry landing in the earliest-registry-order feed; (2) the stream is
pulled ONCE by the converged path vs 3× by the legacy path; (3) neither path writes any
article_feeds rows at ingest (the gate-safety invariant — enrich PROMOTE makes them downstream).

Fully isolated: the FreshRSS client + pacing + the full-text dispatch are mocked (no network /
no broker); throwaway ``ZZ*`` feeds/rules/articles, self-cleaning. No live FreshRSS.

    docker compose -p pharmaci_staging run --rm --no-deps api python tests/test_fetch_convergence_replay_parity.py
"""
from __future__ import annotations

import sys
import uuid as _uuid
from datetime import datetime, timezone

from sqlalchemy import text

import app.indications as _ind
import workers.crawl_tasks as _ct
import workers.freshrss_fetch_tasks as fr
from app.config import settings
from app.database import SessionLocal
from crawler.spiders.base_spider import url_hash

FAILURES: list[str] = []
FEEDS = ["ZZMASH", "ZZAUD", "ZZALD"]   # registry/Beat order: ZZMASH < ZZAUD < ZZALD
_U1 = "http://zzconv.example/e1-mash"
_U2 = "http://zzconv.example/e2-both"   # matches ZZMASH + ZZAUD -> must land in ZZMASH
_U3 = "http://zzconv.example/e3-ald"
_U4 = "http://zzconv.example/e4-nomatch"


def check(name: str, cond: bool, detail: str = "") -> None:
    print(f"  [{'PASS' if cond else 'FAIL'}] {name}" + (f"  ({detail})" if detail else ""))
    if not cond:
        FAILURES.append(name)


def _entry(eid: str, title: str, url: str) -> dict:
    ts = int(datetime.now(timezone.utc).timestamp())   # recent → not stale
    return {
        "id": eid, "title": title, "summary": {"content": title},
        "canonical": [{"href": url}], "published": ts, "origin": {"title": "ZZ Conv Pub"},
    }


_ENTRIES = [
    _entry("zz/e1", "zzmashterm resmetirom readout", _U1),
    _entry("zz/e2", "zzmashterm and zzaudterm combined study", _U2),
    _entry("zz/e3", "zzaldterm cirrhosis update", _U3),
    _entry("zz/e4", "unrelated weather report", _U4),
]


class _FakeClient:
    """In-memory FreshRSS stand-in — counts pulls, returns the frozen entries, no network."""
    calls = 0

    def __init__(self, *a, **k):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def login(self):
        pass

    def unread_entries(self, label=None, count=500):
        _FakeClient.calls += 1
        return list(_ENTRIES)

    def mark_read(self, ids):
        pass


def _pairs(db) -> set:
    rows = db.execute(text(
        "SELECT rd.url_hash, a.feed_key FROM articles a "
        "JOIN raw_documents rd ON rd.id = a.raw_doc_id "
        "WHERE a.url LIKE 'http://zzconv.example/%'"
    )).all()
    return {(uh, fk) for uh, fk in rows}


def _wipe_articles(db) -> None:
    db.execute(text("DELETE FROM article_feeds WHERE article_id IN "
                    "(SELECT id FROM articles WHERE url LIKE 'http://zzconv.example/%')"))
    db.execute(text("DELETE FROM articles WHERE url LIKE 'http://zzconv.example/%'"))
    db.execute(text("DELETE FROM raw_documents WHERE url LIKE 'http://zzconv.example/%'"))
    db.commit()


def main() -> int:
    # ── isolate from network / broker / pacing ──
    fr.FreshRSSClient = _FakeClient
    fr.human_pause = lambda *a, **k: None
    fr.maybe_macro_pause = lambda *a, **k: None
    fr.random.uniform = lambda *a, **k: 0          # the 0-30s startup sleep -> 0
    _ct.fetch_full_text.delay = lambda *a, **k: None
    _ct.fetch_full_text.apply_async = lambda *a, **k: None
    _ind.get_enabled_keys = lambda db: list(FEEDS)   # converged path enumerates these, in order
    # Isolate from staging's global allowlist + per-feed filter config (not what B1 changes) so
    # the test exercises the matcher / winner / pull-count / dedup logic. Both paths use these
    # identically, so parity is preserved.
    fr.load_allowlist = lambda db: {"enabled": False, "patterns": []}
    fr.load_filter_config = lambda db, fk: {
        "blocked_publishers": [], "exclude_keywords": [], "include_keywords": [],
        "recency_hours": 8760,
    }
    settings.freshrss_api_user = settings.freshrss_api_user or "zz"
    settings.freshrss_api_password = settings.freshrss_api_password or "zz"

    db = SessionLocal()
    try:
        # ── seed throwaway feeds + rules (positions encode the Beat order) ──
        db.execute(text(
            "INSERT INTO therapy_areas (id, key, label, position, enabled) VALUES "
            "(gen_random_uuid(), 'ZZMASH', 'ZZ MASH', 900, true),"
            "(gen_random_uuid(), 'ZZAUD', 'ZZ AUD', 901, true),"
            "(gen_random_uuid(), 'ZZALD', 'ZZ ALD', 902, true) ON CONFLICT (key) DO NOTHING"
        ))
        db.execute(text(
            "INSERT INTO keyword_rules (id, feed_key, tab, terms, priority, group_no, position) VALUES "
            "(gen_random_uuid(), 'ZZMASH', 'asset', '{\"indication\": [\"zzmashterm\"]}', 'high', 1, 0),"
            "(gen_random_uuid(), 'ZZAUD', 'asset', '{\"indication\": [\"zzaudterm\"]}', 'high', 1, 0),"
            "(gen_random_uuid(), 'ZZALD', 'asset', '{\"indication\": [\"zzaldterm\"]}', 'high', 1, 0)"
        ))
        db.commit()
        _wipe_articles(db)   # in case a prior aborted run left rows

        # ── OLD path: 3 per-feed pulls, in Beat order (flag OFF) ──
        settings.ingest_nm_enabled = False
        _FakeClient.calls = 0
        for fk in FEEDS:
            fr.fetch_publisher_feed(fk)
        old_pairs = _pairs(db)
        old_calls = _FakeClient.calls

        _wipe_articles(db)

        # ── NEW path: one converged pull (flag ON) ──
        settings.ingest_nm_enabled = True
        _FakeClient.calls = 0
        fr.fetch_all_feeds()
        new_pairs = _pairs(db)
        new_calls = _FakeClient.calls
        af_rows = db.execute(text(
            "SELECT count(*) FROM article_feeds af JOIN articles a ON a.id = af.article_id "
            "WHERE a.url LIKE 'http://zzconv.example/%'"
        )).scalar_one()

        # ── assertions ──
        check("OLD path produced the expected 3 Articles (e1,e2,e3; e4 unmatched)",
              len(old_pairs) == 3, str(sorted(old_pairs)))
        check("NEW (converged) == OLD (url_hash, feed_key) set — byte-identical membership",
              new_pairs == old_pairs, f"new={sorted(new_pairs)} old={sorted(old_pairs)}")
        check("multi-feed entry e2 lands in ZZMASH (earliest registry order == legacy first-writer)",
              (url_hash(_U2), "ZZMASH") in new_pairs, str(sorted(new_pairs)))
        check("converged path pulls the stream ONCE (vs 3× legacy)",
              new_calls == 1 and old_calls == 3, f"new_calls={new_calls} old_calls={old_calls}")
        check("B1 writes NO article_feeds rows at ingest (gate-safety; PROMOTE does it later)",
              af_rows == 0, f"{af_rows} rows")
    finally:
        try:
            db.rollback()
        except Exception:  # noqa: BLE001
            pass
        _wipe_articles(db)
        db.execute(text("DELETE FROM keyword_rules WHERE feed_key IN ('ZZMASH','ZZAUD','ZZALD')"))
        db.execute(text("DELETE FROM feed_filter_configs WHERE feed_key IN ('ZZMASH','ZZAUD','ZZALD')"))
        db.execute(text("DELETE FROM therapy_areas WHERE key IN ('ZZMASH','ZZAUD','ZZALD')"))
        db.commit()
        db.close()

    print()
    if FAILURES:
        print(f"RESULT: FAIL ({len(FAILURES)} failing): {', '.join(FAILURES)}")
        return 1
    print("RESULT: PASS — converged fetch_all_feeds reproduces the legacy 3-pull Article set "
          "(same url_hash/feed_key, multi-feed→earliest registry feed), pulls once, writes no "
          "article_feeds at ingest (P2-B1)")
    return 0


if __name__ == "__main__":
    sys.exit(main())

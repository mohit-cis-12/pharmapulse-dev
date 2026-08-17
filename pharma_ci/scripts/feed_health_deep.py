"""Second pass on the feed audit: WHY the counts collapse, not just where.

`feed_health_audit.py` showed 82.5% of articles reaching no feed and 93% of some rosters never
matching. Neither number is a defect on its own — the platform deliberately crawls broadly and
filters hard, and an article can join a feed by CONTENT ROUTING (registry vocabulary) without any
keyword rule matching, which leaves `matched_rule_id` NULL. So a rule that never appears there is
not necessarily unused, and an orphaned article is not necessarily lost news.

This separates those cases:

* membership PROVENANCE per feed — rule-driven vs content-routed. A feed running entirely on
  content routing has a rule roster that is decoration, and one running entirely on rules has no
  safety net when an analyst's vocabulary misses.
* where a specific feed's crawled articles actually went, which distinguishes "we never fetched
  it" from "we fetched it and routed it elsewhere" from "we fetched it and dropped it".
* what the orphans ARE, so 82.5% can be judged as healthy filtering or as silent loss.

Read-only. Safe on production.

    python scripts/feed_health_deep.py [--feed MYB] [--days 30]
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import text  # noqa: E402

from app.database import SessionLocal  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--days", type=int, default=30)
    ap.add_argument("--feed", default="MYB", help="feed to trace in detail")
    args = ap.parse_args()
    d, feed = int(args.days), args.feed.upper()

    with SessionLocal() as db:
        def q(sql: str):
            return db.execute(text(sql)).all()

        def one(sql: str):
            return db.execute(text(sql)).scalar()

        print(f"\nfeed_health_deep — {d}d window\n")

        print("== MEMBERSHIP PROVENANCE: is a feed run by its RULES or by content routing? ==")
        print(f"{'feed':<12} {'members':>8} {'by_rule':>8} {'by_content':>11} {'rule%':>7}")
        for k, tot, byrule in q(f"""
            SELECT feed_key, count(*), count(*) FILTER (WHERE matched_rule_id IS NOT NULL)
            FROM article_feeds WHERE created_at > now()-interval '{d} days'
            GROUP BY feed_key ORDER BY feed_key"""):
            pc = round(100.0 * byrule / tot, 1) if tot else 0.0
            note = ""
            if tot and pc == 0:
                note = "  <- rules contribute NOTHING; feed runs purely on vocabulary"
            elif pc >= 99:
                note = "  <- no content-routing safety net"
            print(f"{k:<12} {tot:>8} {byrule:>8} {tot-byrule:>11} {pc:>7}{note}")

        print(f"\n== TRACE {feed}: its sources crawl fine — where do the articles GO? ==")
        src = f"(SELECT source_id FROM source_feeds WHERE feed_key='{feed}')"
        n_art = one(f"""SELECT count(*) FROM articles a
            WHERE a.created_at > now()-interval '{d} days' AND a.source_id IN {src}""")
        print(f"   articles from {feed} sources ({d}d): {n_art}")
        landed = q(f"""SELECT af.feed_key, count(*) FROM article_feeds af
            JOIN articles a ON a.id=af.article_id
            WHERE a.created_at > now()-interval '{d} days' AND a.source_id IN {src}
            GROUP BY af.feed_key ORDER BY 2 DESC LIMIT 10""")
        if landed:
            print("   they landed in:")
            for fk, n in landed:
                print(f"     {fk:<12} {n}")
        else:
            print("   they landed in NO feed at all")
        n_orph = one(f"""SELECT count(*) FROM articles a
            WHERE a.created_at > now()-interval '{d} days' AND a.source_id IN {src}
              AND NOT EXISTS (SELECT 1 FROM article_feeds af WHERE af.article_id=a.id)""")
        print(f"   of the {n_art}, {n_orph} reached no feed at all")
        print(f"   sample titles that reached nothing:")
        for (t,) in q(f"""SELECT left(coalesce(a.title,'(no title)'),86) FROM articles a
            WHERE a.created_at > now()-interval '{d} days' AND a.source_id IN {src}
              AND NOT EXISTS (SELECT 1 FROM article_feeds af WHERE af.article_id=a.id)
            ORDER BY a.created_at DESC LIMIT 8"""):
            print(f"     - {t}")

        print(f"\n== WHAT ARE THE ORPHANS? (articles reaching no feed, {d}d) ==")
        cols = {r[0] for r in q("SELECT column_name FROM information_schema.columns "
                                "WHERE table_name='articles'")}
        for col in ("content_type", "feed_category", "dedup_level"):
            if col not in cols:
                continue
            print(f"   by {col}:")
            for v, n in q(f"""SELECT coalesce(cast(a.{col} as text),'(null)'), count(*)
                FROM articles a WHERE a.created_at > now()-interval '{d} days'
                  AND NOT EXISTS (SELECT 1 FROM article_feeds af WHERE af.article_id=a.id)
                GROUP BY 1 ORDER BY 2 DESC LIMIT 6"""):
                print(f"     {str(v)[:34]:<36} {n:>7}")

        dup = one(f"""SELECT count(*) FROM articles a
            WHERE a.created_at > now()-interval '{d} days' AND a.duplicate_of IS NOT NULL""")
        print(f"\n   articles marked as duplicates: {dup}")
        short = one(f"""SELECT count(*) FROM articles a
            WHERE a.created_at > now()-interval '{d} days'
              AND coalesce(length(a.cleaned_text),0) < 200""")
        print(f"   articles with <200 chars of text: {short}   <- nothing to judge relevance on")

        print(f"\n== TOP SOURCES PRODUCING ORPHANS (crawled, parsed, routed nowhere) ==")
        for name, n, feeds in q(f"""
            SELECT left(coalesce(s.name,'(unnamed)'),34), count(*),
                   coalesce((SELECT string_agg(DISTINCT sf.feed_key,' ') FROM source_feeds sf
                             WHERE sf.source_id=s.id),'-')
            FROM articles a JOIN sources s ON s.id=a.source_id
            WHERE a.created_at > now()-interval '{d} days'
              AND NOT EXISTS (SELECT 1 FROM article_feeds af WHERE af.article_id=a.id)
            GROUP BY s.id, s.name ORDER BY 2 DESC LIMIT 12"""):
            print(f"   {n:>6}  [{feeds[:18]:<18}] {name}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

"""Third pass: is the 82.5% orphan rate healthy filtering, or is real news being dropped?

The orphan population is dominated by broad aggregators — a pharma newswire, a PR distribution
service, generic regulator calendars — where discarding most of the volume is exactly right.
But the same list contains **asset-specific PubMed queries** (`PubMed — SHR-RAS001`,
`PubMed — BI3706674`), and those are a different case entirely: a search for one KRAS asset by
name should return papers about that asset, so hundreds of them reaching no feed is either a
routing miss or a query that does not mean what it looks like.

This samples titles per orphan-producing source so the two can be told apart by reading them,
rather than inferred from a count.

Read-only. Safe on production.

    python scripts/feed_health_orphans.py [--days 30] [--sources 6] [--titles 5]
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
    ap.add_argument("--sources", type=int, default=6)
    ap.add_argument("--titles", type=int, default=5)
    ap.add_argument("--like", default="PubMed", help="only sources whose name matches this")
    args = ap.parse_args()
    d = int(args.days)

    with SessionLocal() as db:
        def q(sql: str, **kw):
            return db.execute(text(sql), kw).all()

        print(f"\nfeed_health_orphans — {d}d window\n")
        print(f"== ORPHANS from sources matching {args.like!r} — are these real misses? ==")
        srcs = q(f"""
            SELECT s.id, left(coalesce(s.name,'(unnamed)'),46), count(*),
                   coalesce((SELECT string_agg(DISTINCT sf.feed_key,' ') FROM source_feeds sf
                             WHERE sf.source_id=s.id),'-')
            FROM articles a JOIN sources s ON s.id=a.source_id
            WHERE a.created_at > now()-interval '{d} days'
              AND s.name ILIKE :pat
              AND NOT EXISTS (SELECT 1 FROM article_feeds af WHERE af.article_id=a.id)
            GROUP BY s.id, s.name ORDER BY 3 DESC LIMIT {int(args.sources)}""",
                  pat=f"%{args.like}%")
        for sid, name, n, feeds in srcs:
            print(f"\n   [{feeds[:14]:<14}] {n:>5} orphans  {name}")
            for (t, wc) in q(f"""
                SELECT left(coalesce(a.title,'(no title)'),84),
                       coalesce(length(a.cleaned_text),0)
                FROM articles a
                WHERE a.created_at > now()-interval '{d} days' AND a.source_id = :s
                  AND NOT EXISTS (SELECT 1 FROM article_feeds af WHERE af.article_id=a.id)
                ORDER BY a.created_at DESC LIMIT {int(args.titles)}""", s=str(sid)):
                print(f"       ({wc:>6} chars) {t}")

        print(f"\n== ARE THEY EMPTY? text length of orphans vs routed articles ==")
        for label, cond in [("orphaned", "NOT EXISTS (SELECT 1 FROM article_feeds af WHERE af.article_id=a.id)"),
                            ("routed",   "EXISTS (SELECT 1 FROM article_feeds af WHERE af.article_id=a.id)")]:
            r = q(f"""SELECT count(*), round(avg(coalesce(length(a.cleaned_text),0))),
                       count(*) FILTER (WHERE coalesce(length(a.cleaned_text),0) < 200)
                    FROM articles a WHERE a.created_at > now()-interval '{d} days' AND {cond}""")[0]
            pc = round(100.0 * r[2] / r[0], 1) if r[0] else 0
            print(f"   {label:<9} n={r[0]:>6}  mean_chars={str(r[1]):>7}  under_200_chars={r[2]:>6} ({pc}%)")

        print(f"\n== AUD / ALD / MASH: one source each — what is it, and is it producing? ==")
        for r in q(f"""
            SELECT sf.feed_key, left(coalesce(s.name,'(unnamed)'),40), left(s.url,52),
                   cast(s.status as text),
                   (SELECT count(*) FROM source_crawl_runs c WHERE c.source_id=s.id
                      AND c.started_at > now()-interval '7 days' AND c.status='success'),
                   (SELECT count(*) FROM articles a WHERE a.source_id=s.id
                      AND a.created_at > now()-interval '{d} days')
            FROM source_feeds sf JOIN sources s ON s.id=sf.source_id
            WHERE sf.feed_key IN ('AUD','ALD','MASH') ORDER BY sf.feed_key"""):
            print(f"   {r[0]:<6} {r[3]:<8} ok7d={r[4]:<4} articles{d}d={r[5]:<5} {r[1]}")
            print(f"          {r[2]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

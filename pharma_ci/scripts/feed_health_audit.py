"""Per-feed ingestion audit — is news actually reaching every feed, and where does it leak?

Crawl success is NOT the question. Every feed on production crawls at 95-99%, and a feed can
crawl perfectly and still show a client nothing: the pipeline has five stages after the fetch, and
a failure in any of them is silent.

    crawl -> raw_documents -> articles -> enrichment -> routing -> article_feeds membership

`article_feeds` is the only stage a client can see. This script walks the whole chain per feed and
prints where the count collapses, because "the crawler is healthy" has repeatedly been true at the
same time as "the feed is empty" — the missing UNIQUE constraint that voided every membership
write, the relevance gate that dropped regulator documents, the recency gate overwritten by
re-enqueued stranded articles, and a keyword column of sub-4-character terms that made a whole
rule inert without erroring.

Read-only. Safe on production.

    python scripts/feed_health_audit.py
    python scripts/feed_health_audit.py --days 7
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import text  # noqa: E402

from app.database import SessionLocal  # noqa: E402

#: A feed whose newest membership is older than this is not merely quiet, it has stopped.
_STALE_HOURS = 36


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--days", type=int, default=30)
    args = ap.parse_args()
    d = int(args.days)
    findings: list[str] = []

    with SessionLocal() as db:
        def q(sql: str):
            return db.execute(text(sql)).all()

        def one(sql: str):
            return db.execute(text(sql)).scalar()

        print(f"\nfeed_health_audit — {d}-day window, production data, read-only\n")

        # ── 1. the funnel, per feed ────────────────────────────────────────────────────────
        print("== THE FUNNEL: does what we crawl reach the feed? ==")
        print(f"{'feed':<12} {'srcs':>5} {'crawl_ok%':>9} {'raw':>7} {'articles':>9} "
              f"{'members':>8} {'art/raw%':>9} {'hrs_since':>10}")
        rows = q(f"""
        WITH src AS (
          SELECT sf.feed_key, count(DISTINCT sf.source_id) n FROM source_feeds sf GROUP BY 1),
        cr AS (
          SELECT sf.feed_key, count(*) runs, count(*) FILTER (WHERE r.status='success') ok
          FROM source_crawl_runs r JOIN source_feeds sf ON sf.source_id=r.source_id
          WHERE r.started_at > now()-interval '{d} days' GROUP BY 1),
        raw AS (
          SELECT sf.feed_key, count(*) n FROM raw_documents rd
          JOIN source_feeds sf ON sf.source_id=rd.source_id
          WHERE rd.created_at > now()-interval '{d} days' GROUP BY 1),
        art AS (
          SELECT sf.feed_key, count(*) n FROM articles a
          JOIN source_feeds sf ON sf.source_id=a.source_id
          WHERE a.created_at > now()-interval '{d} days' GROUP BY 1),
        mem AS (
          SELECT feed_key, count(*) n, max(created_at) last
          FROM article_feeds WHERE created_at > now()-interval '{d} days' GROUP BY 1),
        allmem AS (SELECT feed_key, max(created_at) last FROM article_feeds GROUP BY 1)
        SELECT ta.key, coalesce(src.n,0),
               round(100.0*cr.ok/nullif(cr.runs,0),1),
               coalesce(raw.n,0), coalesce(art.n,0), coalesce(mem.n,0),
               round(100.0*art.n/nullif(raw.n,0),1),
               round(extract(epoch from (now()-allmem.last))/3600.0,1)
        FROM therapy_areas ta
        LEFT JOIN src ON src.feed_key=ta.key      LEFT JOIN cr  ON cr.feed_key=ta.key
        LEFT JOIN raw ON raw.feed_key=ta.key      LEFT JOIN art ON art.feed_key=ta.key
        LEFT JOIN mem ON mem.feed_key=ta.key      LEFT JOIN allmem ON allmem.feed_key=ta.key
        WHERE ta.enabled ORDER BY ta.key""")
        for k, nsrc, okpc, nraw, nart, nmem, artpc, hrs in rows:
            mark = ""
            if hrs is None:
                mark = "  <- NEVER received an article"
                findings.append(f"{k}: has NEVER received an article")
            elif float(hrs) > _STALE_HOURS:
                mark = f"  <- STALE ({hrs}h)"
                findings.append(f"{k}: no new article in {hrs}h")
            if nsrc and nraw and not nmem:
                mark += "  <- crawls but NOTHING routes"
                findings.append(f"{k}: {nraw} raw docs in {d}d but 0 memberships")
            print(f"{k:<12} {nsrc:>5} {str(okpc):>9} {nraw:>7} {nart:>9} {nmem:>8} "
                  f"{str(artpc):>9} {str(hrs):>10}{mark}")

        # ── 2. rules that can never fire ───────────────────────────────────────────────────
        print("\n== RULES THAT CANNOT FIRE: a rule matching nothing is invisible, not noisy ==")
        try:
            from app.query_builder import column_is_unmatchable
            bad = {}
            for fk, slug, terms in q("SELECT feed_key, slug, terms FROM keyword_rules WHERE active"):
                cols = [c for c, v in (terms or {}).items() if v and column_is_unmatchable(v)]
                if cols:
                    bad.setdefault(fk, []).append((slug, cols))
            if not bad:
                print("   none — every active rule has at least one matchable column per AND-group")
            for fk, items in sorted(bad.items()):
                print(f"   {fk:<12} {len(items):>4} inert rule(s), e.g. {items[0][0]} (cols {items[0][1]})")
                findings.append(f"{fk}: {len(items)} rules can never match (unmatchable column)")
        except Exception as exc:  # noqa: BLE001
            print(f"   (skipped: {exc})")

        # ── 3. has each rule ever actually matched? ────────────────────────────────────────
        print("\n== RULE EFFECTIVENESS: how many active rules have EVER matched an article? ==")
        print(f"{'feed':<12} {'active':>7} {'ever_matched':>13} {'never':>7} {'dead%':>7}")
        for k, act, used in q(f"""
            SELECT kr.feed_key, count(*),
                   count(*) FILTER (WHERE EXISTS (
                     SELECT 1 FROM article_feeds af WHERE af.matched_rule_id = kr.id))
            FROM keyword_rules kr WHERE kr.active GROUP BY kr.feed_key ORDER BY kr.feed_key"""):
            never = act - used
            pc = round(100.0 * never / act, 1) if act else 0.0
            flag = "  <- most of this roster has never fired" if pc >= 80 else ""
            print(f"{k:<12} {act:>7} {used:>13} {never:>7} {pc:>7}{flag}")
            if pc >= 80 and act >= 20:
                findings.append(f"{k}: {never}/{act} active rules ({pc}%) have never matched anything")

        # ── 4. enrichment quality ─────────────────────────────────────────────────────────
        print("\n== ENRICHMENT: a 402 or a timeout silently degrades articles, it does not error ==")
        cols = {r[0] for r in q("SELECT column_name FROM information_schema.columns "
                                "WHERE table_name='articles'")}
        model_col = next((c for c in ("enrichment_model", "llm_model", "model", "analysis_model")
                          if c in cols), None)
        if model_col:
            for m, n in q(f"""SELECT coalesce({model_col},'(null)'), count(*) FROM articles
                WHERE created_at > now()-interval '{d} days'
                GROUP BY 1 ORDER BY 2 DESC LIMIT 8"""):
                flag = "  <- DEGRADED: no LLM ran" if "heuristic" in str(m).lower() else ""
                print(f"   {str(m)[:38]:<40} {n:>8}{flag}")
                if "heuristic" in str(m).lower() and n > 100:
                    findings.append(f"enrichment: {n} articles fell back to {m} (no LLM)")
        else:
            print(f"   (no model column found; articles has: {sorted(cols)[:12]}…)")

        # ── 5. orphans: crawled, parsed, and then dropped ─────────────────────────────────
        print("\n== ORPHANS: articles that exist but reach NO feed ==")
        tot = one(f"SELECT count(*) FROM articles WHERE created_at > now()-interval '{d} days'")
        orph = one(f"""SELECT count(*) FROM articles a
            WHERE a.created_at > now()-interval '{d} days'
              AND NOT EXISTS (SELECT 1 FROM article_feeds af WHERE af.article_id=a.id)""")
        pc = round(100.0 * orph / tot, 1) if tot else 0.0
        print(f"   {orph} of {tot} articles ({pc}%) have no feed membership")
        if pc > 60:
            findings.append(f"{pc}% of all articles reach no feed at all")

        print("\n" + "=" * 78)
        if findings:
            print(f"FINDINGS ({len(findings)}):")
            for f in findings:
                print(f"  * {f}")
        else:
            print("No structural gaps found.")
        print("=" * 78 + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())

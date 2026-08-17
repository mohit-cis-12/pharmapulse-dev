"""Flag the sources that would need the residential proxy tier, so its cost is known BEFORE buying.

Tier 3 (`crawler/stealth_fetcher.py`) is opt-in per source via `sources.requires_proxy` — the flag
`rss_spider` and `ProxyMiddleware` always honoured and `stealth_fetch` now honours too. Marking a
source costs nothing while `PROXY_POOL_ENABLED` is false (`_proxy_configured()` short-circuits),
so this can run today and answer the only question that matters about a purchase: **how many
sources, and how much bandwidth?**

A source qualifies when, over the window, it has **never once succeeded** and its failures carry
`blocked=True` — the stealth fetcher's own judgement that it met an anti-bot wall rather than a
dead link. Measured on production 2026-08-17: 28 sources, 407 wasted attempts in 30 days, across
every live feed (SCZ 9, ES_SCLC 4, KRAS 4, ACC 3, BC_HRP 2, AML 2, MYB 2) — Lundbeck x2, Eisai x2,
Business Wire x2, Meiji, McKesson Biologics, TGA.

Deliberately NOT marked: a source that sometimes succeeds (the block is intermittent and a proxy
is not the answer), a 404 (the page is gone — that is curation, not bot protection), and anything
`paused` (an operator said stop). Marking those would inflate the bill for no coverage.

    python scripts/mark_proxy_candidates.py                 # dry run (default)
    python scripts/mark_proxy_candidates.py --apply
    python scripts/mark_proxy_candidates.py --unmark --apply   # undo

Idempotent: a source already flagged is not a candidate, so re-running changes nothing.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import text  # noqa: E402

from app.database import SessionLocal  # noqa: E402

_SQL = """
WITH r AS (
    SELECT source_id,
           count(*)                                   AS runs,
           count(*) FILTER (WHERE status = 'success') AS ok,
           max(error)                                 AS err
    FROM source_crawl_runs
    WHERE started_at > now() - interval '{days} days'
    GROUP BY source_id
)
SELECT s.id, s.name, s.url, s.requires_proxy, r.runs,
       (SELECT string_agg(DISTINCT sf.feed_key, ' ') FROM source_feeds sf
         WHERE sf.source_id = s.id) AS feeds
FROM r JOIN sources s ON s.id = r.source_id
WHERE r.ok = 0
  AND r.err LIKE '%blocked=True%'
  AND s.status <> 'paused'
ORDER BY r.runs DESC
"""


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--days", type=int, default=30)
    ap.add_argument("--apply", action="store_true", help="write. Omit for a dry run (default).")
    ap.add_argument("--unmark", action="store_true", help="clear the flag instead of setting it")
    args = ap.parse_args()

    want = not args.unmark
    with SessionLocal() as db:
        rows = db.execute(text(_SQL.format(days=int(args.days)))).all()
        todo = [r for r in rows if bool(r[3]) is not want]

        print(f"\nmark_proxy_candidates — {args.days}-day window"
              f"   [{'APPLY' if args.apply else 'DRY RUN — nothing written'}]\n")
        print(f"  {len(rows)} source(s) are bot-blocked and have NEVER succeeded")
        print(f"  {sum(r[4] for r in rows)} crawl attempts wasted on them in the window")
        print(f"  {len(todo)} need their requires_proxy flag "
              f"{'set' if want else 'cleared'}\n")
        for _sid, name, url, _rp, runs, feeds in todo[:20]:
            print(f"    [{(feeds or '-')[:12]:<12}] {runs:>4} runs  {str(name)[:32]:<34} {url[:42]}")
        if len(todo) > 20:
            print(f"    ... and {len(todo) - 20} more")

        if args.apply and todo:
            # CAST is required: `sources.id` is UUID and the bound list is text, which postgres
            # refuses with "No operator matches the given name and argument types".
            db.execute(text("UPDATE sources SET requires_proxy = :w "
                            "WHERE id = ANY(CAST(:ids AS uuid[]))"),
                       {"w": want, "ids": [str(r[0]) for r in todo]})
            db.commit()
            print(f"\n  {len(todo)} source(s) updated.")
            print("  This changes NOTHING until a real pool is configured and PROXY_POOL_ENABLED")
            print("  is true — verify one first with scripts/preflight_proxy_pool.py.\n")
        elif todo:
            print("\n  Re-run with --apply to write.\n")
        else:
            print("  Nothing to do.\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())

# INIT-CHAIN: no
#   A one-off operator tool, and it must STAY out of the init chain: wiring it in
#   would re-hide articles on every single deploy, against whatever --before date
#   was baked into the command. It is destructive-by-design and only ever runs
#   with a human choosing the scope and reading the dry-run first.
"""One-time cleanup — hide feed items that predate a cutoff date.

Written for 2026-08-06: the four KRAS feeds were filled with press releases back
to 2010 by the enrich-resurrection defect (see the recency-gate fix). The code
fix stops NEW old news arriving; this retires what already landed.

Hides by flipping ``articles.status`` to ``filtered_out`` — the same verdict the
recency gate reaches, and the status ``app/api/feed.py`` already excludes. The
``article_feeds`` membership rows are deliberately left alone: they are the
audit trail of where the item was routed, and the feed query never reads a
filtered_out row anyway.

ALWAYS writes an undo file before changing anything, so a mistaken run is one
command to reverse:

    python scripts/backfill_hide_stale_feed_items.py --feed-prefix KRAS --before 2026-08-05
    python scripts/backfill_hide_stale_feed_items.py --feed-prefix KRAS --before 2026-08-05 --apply
    python scripts/backfill_hide_stale_feed_items.py --undo /tmp/hide_stale_<stamp>.json
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone

from sqlalchemy import func, or_, select

from app.database import SessionLocal
from app.models.article import Article, ArticleStatus
from app.models.article_feed import ArticleFeed
from app.models.enrichment import ArticleAIAnalysis

_EVENT_DATE = func.coalesce(Article.event_date, Article.published_at)


def _select_targets(db, feed_keys: list[str] | None, prefix: str | None,
                    before: datetime, include_undated: bool):
    """Currently-VISIBLE articles in the named feeds whose event date precedes
    ``before``. Mirrors the feed query's own visibility rules (status filter +
    the INNER JOIN onto the analysis) so the count means "rows a reader sees"."""
    feed_cond = (
        ArticleFeed.feed_key.in_(feed_keys) if feed_keys
        else ArticleFeed.feed_key.like(f"{prefix}%")
    )
    date_cond = _EVENT_DATE < before
    if include_undated:
        date_cond = or_(date_cond, _EVENT_DATE.is_(None))
    return (
        select(Article.id, Article.title, _EVENT_DATE.label("evt"))
        .join(ArticleFeed, ArticleFeed.article_id == Article.id)
        .join(ArticleAIAnalysis, ArticleAIAnalysis.article_id == Article.id)
        .where(
            feed_cond,
            Article.status.notin_([ArticleStatus.filtered_out, ArticleStatus.duplicate]),
            date_cond,
        )
        .distinct()
    )


def _undo(path: str) -> int:
    with open(path, encoding="utf-8") as fh:
        payload = json.load(fh)
    ids = payload["article_ids"]
    prior = payload.get("prior_status", {})
    with SessionLocal() as db:
        restored = 0
        for aid in ids:
            art = db.get(Article, aid)
            if art is None or art.status != ArticleStatus.filtered_out:
                continue        # already changed by something else — leave it
            art.status = ArticleStatus(prior.get(aid, "processed"))
            restored += 1
        db.commit()
    print(f"UNDO — restored {restored}/{len(ids)} article(s) from {path}")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--feeds", help="comma-separated exact feed keys")
    ap.add_argument("--feed-prefix", help="feed key prefix, e.g. KRAS")
    ap.add_argument("--before", help="ISO date; hide items dated strictly before this")
    ap.add_argument("--include-undated", action="store_true",
                    help="also hide items with no event/publish date at all")
    ap.add_argument("--apply", action="store_true", help="write (default is dry-run)")
    ap.add_argument("--undo", help="path to an undo file written by a previous --apply")
    args = ap.parse_args()

    if args.undo:
        return _undo(args.undo)
    if not (args.feeds or args.feed_prefix) or not args.before:
        ap.error("need --before plus one of --feeds / --feed-prefix (or --undo)")

    before = datetime.fromisoformat(args.before).replace(tzinfo=timezone.utc)
    feed_keys = [f.strip() for f in args.feeds.split(",")] if args.feeds else None

    with SessionLocal() as db:
        rows = db.execute(
            _select_targets(db, feed_keys, args.feed_prefix, before, args.include_undated)
        ).all()
        scope = ",".join(feed_keys) if feed_keys else f"{args.feed_prefix}*"
        print(f"== HIDE STALE FEED ITEMS ==  scope={scope}  before={before:%Y-%m-%d}  "
              f"undated={'yes' if args.include_undated else 'no'}")
        print(f"   {len(rows)} visible article(s) would be hidden")
        for aid, title, evt in rows[:15]:
            print(f"   [{str(evt)[:10] or 'undated':10}] {(title or '')[:78]}")
        if len(rows) > 15:
            print(f"   … +{len(rows) - 15} more")

        if not args.apply:
            print("\n   (dry-run — nothing changed. Re-run with --apply.)")
            return 0

        ids = [str(r[0]) for r in rows]
        prior = {}
        for aid in ids:
            art = db.get(Article, aid)
            prior[aid] = art.status.value if art else "processed"
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        undo_path = f"/tmp/hide_stale_{stamp}.json"
        with open(undo_path, "w", encoding="utf-8") as fh:
            json.dump({"scope": scope, "before": args.before,
                       "article_ids": ids, "prior_status": prior}, fh)
        print(f"\n   undo file written FIRST: {undo_path}")

        for aid in ids:
            art = db.get(Article, aid)
            if art is not None:
                art.status = ArticleStatus.filtered_out
        db.commit()
        print(f"   APPLIED — hid {len(ids)} article(s).")
        print(f"   reverse with:  python scripts/backfill_hide_stale_feed_items.py "
              f"--undo {undo_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

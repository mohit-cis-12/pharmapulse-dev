"""Re-enrich ``filtered_out`` articles from trusted-regulator domains so the FIX B carve-out
recovers them retroactively.

Companion to the trusted-regulator relevance carve-out (``materiality.is_trusted_regulatory_source``
+ the ``enrich_article`` bypass). Run AFTER that deploys. An FDA/EMA/MHRA/… document that was
hard-dropped by the single-feed relevance gate is re-run through the (now carve-out-aware) gate:
it is no longer dropped, gets full analysis, and content routing (``article_feeds.is_content``)
decides which feed(s) it surfaces in — an agency doc that names a tracked drug appears in that
drug's feed; a generic one stays hidden (is_content=false) but is no longer ``filtered_out``.

Read-only by default; ``--apply`` re-enqueues ``enrich_article``. Idempotent (enrich is).
  python scripts/backfill_regulator_reenrich.py                 # dry-run: counts + sample
  python scripts/backfill_regulator_reenrich.py --apply
  python scripts/backfill_regulator_reenrich.py --apply --days 30 --limit 1000 --content-only
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from datetime import datetime, timedelta, timezone  # noqa: E402

from sqlalchemy import or_, select  # noqa: E402

from app.database import SessionLocal  # noqa: E402
from app.materiality import (  # noqa: E402
    content_indications,
    is_low_quality_title,
    is_trusted_regulatory_source,
)
from app.models.article import Article, ArticleStatus  # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--apply", action="store_true", help="re-enqueue enrich (default: dry-run)")
    ap.add_argument("--days", type=int, default=30, help="look-back window in days (default 30)")
    ap.add_argument("--limit", type=int, default=1500, help="max articles (default 1500)")
    ap.add_argument("--content-only", action="store_true",
                    help="only re-enrich docs whose text already matches a tracked indication term "
                         "(highest-yield: they will surface in a feed)")
    args = ap.parse_args()

    cutoff = datetime.now(timezone.utc) - timedelta(days=args.days)
    with SessionLocal() as db:
        rows = db.execute(
            select(Article)
            .where(Article.status == ArticleStatus.filtered_out)
            .where(Article.created_at >= cutoff)
            .where(or_(
                Article.url.ilike("%fda.gov%"), Article.url.ilike("%ema.europa.eu%"),
                Article.url.ilike("%gov.uk%"), Article.url.ilike("%nice.org.uk%"),
                Article.url.ilike("%pmda.go.jp%"), Article.url.ilike("%tga.gov.au%"),
                Article.url.ilike("%canada.ca%"), Article.url.ilike("%ec.europa.eu%"),
                Article.url.ilike("%swissmedic.ch%"), Article.url.ilike("%nmpa.gov.cn%"),
            ))
            .order_by(Article.created_at.desc())
            .limit(args.limit)
        ).scalars().all()

        # Belt-and-braces: confirm the host is really on the trusted-regulatory allowlist (the
        # ILIKE above can catch a fda.gov substring in a Google-redirect URL).
        cand = [a for a in rows
                if is_trusted_regulatory_source(a.url, a.publisher)
                and not is_low_quality_title(a.title)]
        if args.content_only:
            cand = [a for a in cand
                    if content_indications(db, a.title, a.cleaned_text)]

        print(f"== REGULATOR RE-ENRICH ==  {len(cand)} filtered_out trusted-regulator article(s) "
              f"(last {args.days}d{', content-matched' if args.content_only else ''})")
        for a in cand[:15]:
            inds = ",".join(content_indications(db, a.title, a.cleaned_text)) or "-"
            print(f"   [{inds:9}] {(a.title or '')[:80]}")
        if len(cand) > 15:
            print(f"   … +{len(cand) - 15} more")

        if not args.apply:
            print("\n   (dry-run — nothing re-enqueued. Re-run with --apply.)")
            return

        from workers.enrich_tasks import enrich_article
        for a in cand:
            # force=True: every candidate here IS filtered_out and re-admitting it
            # is the whole point of this script. enrich_article now refuses to
            # resurrect a dropped article unless a human asks explicitly.
            enrich_article.delay(str(a.id), force=True)
        print(f"\n   APPLIED — re-enqueued enrich for {len(cand)} article(s).")


if __name__ == "__main__":
    main()

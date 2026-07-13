"""Collapse articles that are the SAME resource under the strengthened URL canonicaliser.

Query-string variance (CT.gov ``?term=…``, PubMed ``?utm_…&fc=…``, Google-Alert
``cd=`` stamps) forked one story into several rows because ``url_hash`` hashed the
raw query. ``crawler.spiders.base_spider.normalize_url`` now unwraps redirectors and
drops that noise; this applies the same key to already-ingested rows.

For each group sharing a canonical URL, the primary is the live (processed) row over
a filtered-out one — tie-broken by the oldest capture — so collapsing never hides a
visible story behind an already-hidden one. The still-visible duplicates are marked
``status=duplicate`` + ``duplicate_of=primary`` (which the feed hides and the "also
reported by" UI reads) and their ``article_feeds`` membership is folded onto the
primary via ``app.dedup.mark_duplicate``. Already-hidden rows are left untouched.

Dry-run by default; ``--apply`` to write.

    docker exec pharma_ci-api-1 python scripts/backfill_url_duplicates.py           # dry-run
    docker exec pharma_ci-api-1 python scripts/backfill_url_duplicates.py --apply
"""
from __future__ import annotations

import sys
from collections import defaultdict

from sqlalchemy import select

from app.database import SessionLocal
from app.dedup import mark_duplicate
from app.models.article import Article, ArticleStatus
from crawler.spiders.base_spider import normalize_url

# A live (processed) row must win over a filtered-out one so that collapsing a
# duplicate group never HIDES a visible story behind an already-hidden row.
_STATUS_RANK = {
    ArticleStatus.processed: 0,
    ArticleStatus.processing: 1,
    ArticleStatus.filtered_out: 2,
}


def _primary_of(group: list) -> Article:
    """The surviving row for a duplicate group: prefer processed > processing >
    filtered_out, tie-broken by the oldest capture (the original), then id."""
    return min(
        group,
        key=lambda a: (_STATUS_RANK.get(a.status, 3), a.created_at, str(a.id)),
    )


def _dupes_to_collapse(group: list, primary: Article) -> list:
    """Non-primary rows still VISIBLE/active — already-hidden rows (filtered_out /
    duplicate) are left untouched (folding them cannot change the feed and only
    risks re-parenting a hidden row)."""
    return [
        a for a in group
        if a.id != primary.id
        and a.status not in (ArticleStatus.filtered_out, ArticleStatus.duplicate)
    ]


def main(apply: bool) -> None:
    with SessionLocal() as db:
        rows = db.execute(
            select(Article)
            .where(Article.status.notin_([ArticleStatus.duplicate]))
            .order_by(Article.created_at.asc())
        ).scalars().all()

        groups: dict[str, list] = defaultdict(list)
        for a in rows:
            raw = a.canonical_url or a.url or ""
            # Only real web resources. A failed browser fetch stores a bogus
            # "chrome-error://chromewebdata/" URL; grouping on that would collapse
            # unrelated articles into one another.
            if not raw.lower().startswith(("http://", "https://")):
                continue
            key = normalize_url(raw)
            if key:
                groups[key].append(a)

        # {canonical_url: (primary, [dups_to_collapse])} — only groups that actually
        # collapse a still-visible row.
        plan: dict[str, tuple] = {}
        for k, v in groups.items():
            if len(v) < 2:
                continue
            primary = _primary_of(v)
            to_collapse = _dupes_to_collapse(v, primary)
            if to_collapse:
                plan[k] = (primary, to_collapse)

        total = sum(len(tc) for _p, tc in plan.values())
        print(f"{len(rows)} articles; {len(plan)} canonical URLs collapse a visible "
              f"duplicate; {total} rows to collapse")
        for k, (primary, tc) in list(plan.items())[:12]:
            print(f"  x{len(tc) + 1}  {k[:70]}")
            print(f"        keep: {(primary.title or '')[:60]!r}")
        if len(plan) > 12:
            print(f"  ... +{len(plan) - 12} more groups")

        if not apply:
            print("\nDRY-RUN — re-run with --apply to write.")
            return

        collapsed = 0
        for _key, (primary, tc) in plan.items():
            for dup in tc:
                try:
                    # exact same resource -> similarity 1.0; ingest carve-out (no plane lock)
                    mark_duplicate(db, dup, primary, 1.0, guard_plane=False)
                    collapsed += 1
                except Exception as exc:  # noqa: BLE001
                    print(f"  fold failed for {dup.id}: {exc}")
                    db.rollback()
        db.commit()
    print(f"\nAPPLIED — collapsed {collapsed} duplicate rows.")


if __name__ == "__main__":
    main(apply="--apply" in sys.argv)

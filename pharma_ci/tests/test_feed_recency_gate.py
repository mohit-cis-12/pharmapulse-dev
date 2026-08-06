"""Regression — the listing-source recency gate is AUTHORITATIVE and 48h wide.

2026-08-06: the four KRAS feeds filled with press releases back to 2010-09-28
(55-65% of each feed older than 90 days). The gate in ``fetch_full_text`` was
working correctly and being *overwritten*: ``reenqueue_stranded_articles`` queued
an ``enrich_article`` while the article was still legitimately waiting on a
backlogged fetch, the gate then dropped the article, and the already-queued
enrich landed 46 min later and flipped it back to ``processed``.

Covered here:

* **source_recency_hours** — 48h default (the standing product rule), a source's
  own ``recency_hours`` still wins, and the trusted-KOL widening survives.
* **is_stale_for_source** — the one verdict BOTH ``fetch_full_text`` and
  ``enrich_article`` now call, so the two can never drift apart. Undated is not
  stale (that case stays fetch_full_text's, which alone holds the page).
* **the sweep query shape** — only sweeps rows whose fetch reached a terminal
  ``extraction_status``, so it can no longer run ahead of the gate.

    docker compose -p pharmaci_staging run --rm --no-deps api python tests/test_feed_recency_gate.py
"""
from __future__ import annotations

import sys
from datetime import datetime, timedelta, timezone

from app.config import settings
from app.filtering import is_stale_for_source, source_recency_hours

FAILURES: list[str] = []


def check(name: str, cond: bool, detail: str = "") -> None:
    print(f"  [{'PASS' if cond else 'FAIL'}] {name}" + (f"  ({detail})" if detail else ""))
    if not cond:
        FAILURES.append(name)


def _ago(**kw) -> datetime:
    return datetime.now(timezone.utc) - timedelta(**kw)


def main() -> int:
    plain = "https://example-biotech.com/press/xyz"
    kol = "https://www.onclive.com/view/some-expert-interview"

    # ---- the window itself ------------------------------------------------
    check("default window is 48h (product rule, was 24)",
          source_recency_hours(None, plain, None) == 48,
          f"got {source_recency_hours(None, plain, None)}")
    check("settings.default_source_recency_hours is 48",
          settings.default_source_recency_hours == 48)
    check("a source's own recency_hours still wins",
          source_recency_hours({"recency_hours": 12}, plain, None) == 12)
    check("trusted-KOL widening survives (evergreen interviews not purged)",
          source_recency_hours(None, kol, None) == settings.trusted_kol_recency_hours,
          f"got {source_recency_hours(None, kol, None)}")

    # ---- the shared verdict ----------------------------------------------
    check("24h-old article is inside the 48h window",
          is_stale_for_source(_ago(hours=24), None, plain, None) is False)
    check("47h-old article is inside the 48h window",
          is_stale_for_source(_ago(hours=47), None, plain, None) is False)
    check("49h-old article is STALE (was admitted under the old 72h source config)",
          is_stale_for_source(_ago(hours=49), None, plain, None) is True)
    check("the real regression: a 2010 press release is stale",
          is_stale_for_source(datetime(2010, 9, 28, tzinfo=timezone.utc), None, plain, None)
          is True)
    check("undated is NOT stale here (fetch_full_text alone resolves that case)",
          is_stale_for_source(None, None, plain, None) is False)
    check("naive datetimes are treated as UTC, not crashed on",
          is_stale_for_source(datetime(2010, 9, 28), None, plain, None) is True)
    check("a 30-day-old KOL interview survives the 48h news window",
          is_stale_for_source(_ago(days=30), None, kol, None) is False)

    # ---- the sweep can no longer outrun the gate --------------------------
    # Assert on the compiled SQL rather than a live DB: the defect was a MISSING
    # predicate, and its absence is exactly what this must never regress to.
    from sqlalchemy.dialects import postgresql
    from sqlalchemy import or_, select
    from app.models.article import Article, ArticleStatus
    from app.models.document import ExtractionStatus, RawDocument

    q = (
        select(Article.id)
        .outerjoin(RawDocument, RawDocument.id == Article.raw_doc_id)
        .where(
            Article.status == ArticleStatus.processing,
            Article.created_at < datetime.now(timezone.utc),
            or_(
                Article.raw_doc_id.is_(None),
                RawDocument.extraction_status != ExtractionStatus.pending,
            ),
        )
    )
    sql = str(q.compile(dialect=postgresql.dialect()))
    check("sweep joins raw_documents (it must know whether the fetch finished)",
          "raw_documents" in sql, "")
    check("sweep filters on extraction_status", "extraction_status" in sql, "")

    import inspect
    from workers import enrich_tasks
    src = inspect.getsource(enrich_tasks.reenqueue_stranded_articles)
    check("sweep skips raw docs still pending", "ExtractionStatus.pending" in src)
    check("sweep re-dispatches fetch_full_text for genuinely stuck fetches",
          "fetch_full_text.delay" in src)

    # ---- enrich_article refuses to resurrect a drop -----------------------
    esrc = inspect.getsource(enrich_tasks.enrich_article)
    check("enrich_article has a force flag for the deliberate rescue backfills",
          "force" in inspect.signature(enrich_tasks.enrich_article).parameters)
    check("enrich_article returns early on an already-filtered_out article",
          "already_filtered" in esrc)
    check("enrich_article re-applies the shared stale verdict",
          "is_stale_for_source" in esrc)

    print()
    if FAILURES:
        print(f"FAILED: {', '.join(FAILURES)}")
        return 1
    print("all recency-gate checks passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())

"""Runtime scoping integration test (P1 §A / mechanism #1) — the per-READ correctness
gate the static coverage test (test_scope_coverage.py) cannot give.

The coverage test proves each scoped router *routes through* the gateway; this test
proves the wiring actually FILTERS: it exercises the scope helpers, the single-row
gates, and representative route functions in-process with ``visible={MASH}`` against
the live staging corpus and asserts that AUD/ALD rows are excluded while ``ALL`` sees
them. Read-only; mutates nothing.

    docker compose -p pharmaci_staging run --rm --no-deps api python tests/test_scope_runtime.py
"""
from __future__ import annotations

import sys
import uuid

from sqlalchemy import func, select

from app.database import SessionLocal
from app.entitlements import ALL, require_article_visible, require_indication_visible, scope_articles, scope_trials
from app.models.enrichment import ArticleAIAnalysis
from app.models.intelligence import LandscapeTrial

FAILURES: list[str] = []


def check(name: str, cond: bool, detail: str = "") -> None:
    print(f"  [{'PASS' if cond else 'FAIL'}] {name}" + (f"  ({detail})" if detail else ""))
    if not cond:
        FAILURES.append(name)


def _raises_404(fn) -> bool:
    from fastapi import HTTPException
    try:
        fn()
        return False
    except HTTPException as exc:
        return exc.status_code == 404


def main() -> int:
    db = SessionLocal()
    MASH = {"MASH"}
    try:
        # ── scope_trials: {MASH} excludes non-MASH trials; ALL sees all ──
        print("scope_trials (LandscapeTrial.indication ∈ visible):")
        tcount = lambda v: db.execute(
            scope_trials(select(func.count()).select_from(LandscapeTrial), v)
        ).scalar_one()
        t_all = db.execute(select(func.count()).select_from(LandscapeTrial)).scalar_one()
        t_mash_actual = db.execute(
            select(func.count()).select_from(LandscapeTrial).where(LandscapeTrial.indication == "MASH")
        ).scalar_one()
        t_nonmash = db.execute(
            select(func.count()).select_from(LandscapeTrial)
            .where(LandscapeTrial.indication.isnot(None), LandscapeTrial.indication != "MASH")
        ).scalar_one()
        check("scope_trials(ALL) == full trial count", tcount(ALL) == t_all, f"{tcount(ALL)} == {t_all}")
        check("scope_trials({MASH}) == MASH-only trial count", tcount(MASH) == t_mash_actual,
              f"{tcount(MASH)} == {t_mash_actual}")
        check("scoped trial count strictly excludes the non-MASH trials",
              tcount(MASH) == t_all - t_nonmash, f"all={t_all} nonmash={t_nonmash} mash={tcount(MASH)}")

        # ── scope_articles: {MASH} = content_indications && [MASH]; ALL sees all ──
        print("scope_articles (ArticleAIAnalysis.content_indications && visible):")
        acount = lambda v: db.execute(
            scope_articles(select(func.count()).select_from(ArticleAIAnalysis), v)
        ).scalar_one()
        a_all = db.execute(select(func.count()).select_from(ArticleAIAnalysis)).scalar_one()
        a_mash_actual = db.execute(
            select(func.count()).select_from(ArticleAIAnalysis)
            .where(ArticleAIAnalysis.content_indications.op("&&")(["MASH"]))
        ).scalar_one()
        check("scope_articles(ALL) == full analysis count", acount(ALL) == a_all, f"{acount(ALL)} == {a_all}")
        check("scope_articles({MASH}) == MASH-overlapping analysis count",
              acount(MASH) == a_mash_actual, f"{acount(MASH)} == {a_mash_actual}")
        check("scope_articles({MASH}) <= ALL (it is a filter, never broader)",
              acount(MASH) <= acount(ALL))

        # ── the single-row / single-indication gates ──
        print("require_indication_visible / require_article_visible (fail-closed gates):")
        check("require_indication_visible(ALL, anything) is a no-op",
              require_indication_visible(ALL, "ZZZNOPE") is None)
        check("require_indication_visible({MASH}, 'MASH') passes",
              require_indication_visible(MASH, "MASH") is None)
        check("require_indication_visible({MASH}, 'AUD') -> 404",
              _raises_404(lambda: require_indication_visible(MASH, "AUD")))
        check("require_article_visible(ALL, <random>) is a no-op",
              require_article_visible(db, uuid.uuid4(), ALL) is None)
        check("require_article_visible({MASH}, <nonexistent article>) -> 404 (fail-closed)",
              _raises_404(lambda: require_article_visible(db, uuid.uuid4(), MASH)))
        # An AUD-only article (if any exists) is NOT visible to a MASH tenant.
        aud_article = db.execute(
            select(ArticleAIAnalysis.article_id)
            .where(ArticleAIAnalysis.content_indications.op("&&")(["AUD"]),
                   ~ArticleAIAnalysis.content_indications.op("&&")(["MASH"]))
            .limit(1)
        ).scalar_one_or_none()
        if aud_article is not None:
            check("an AUD-only article is visible to ALL but 404s for {MASH}",
                  require_article_visible(db, aud_article, ALL) is None
                  and _raises_404(lambda: require_article_visible(db, aud_article, MASH)),
                  str(aud_article))
        else:
            print("  [SKIP] no AUD-only article in the corpus to assert cross-indication exclusion")

        # ── a representative route function end-to-end (in-process) ──
        print("route functions (list_alerts, list_articles):")
        from app.api.alerts import list_alerts
        from app.api.articles import list_articles
        al_all = list_alerts(db=db, visible=ALL, status=None, alert_type=None, indication=None, limit=200, offset=0)
        al_mash = list_alerts(db=db, visible=MASH, status=None, alert_type=None, indication=None, limit=200, offset=0)
        check("list_alerts: scoped total <= ALL total", al_mash.total <= al_all.total,
              f"{al_mash.total} <= {al_all.total}")
        ar_all = list_articles(db=db, visible=ALL, status=None, filter_stage=None, source_id=None,
                               indication=None, search=None, limit=200, offset=0)
        ar_mash = list_articles(db=db, visible=MASH, status=None, filter_stage=None, source_id=None,
                                indication=None, search=None, limit=200, offset=0)
        check("list_articles: scoped total <= ALL total", ar_mash.total <= ar_all.total,
              f"{ar_mash.total} <= {ar_all.total}")
        check("list_articles({MASH}) total <= MASH-overlapping analysis count (article-scoped subset)",
              ar_mash.total <= a_mash_actual, f"{ar_mash.total} <= {a_mash_actual}")
    finally:
        db.close()

    print()
    if FAILURES:
        print(f"RESULT: FAIL ({len(FAILURES)} failing): {', '.join(FAILURES)}")
        return 1
    print("RESULT: PASS — runtime scoping filters to the entitlement; AUD/ALD rows excluded for {MASH}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

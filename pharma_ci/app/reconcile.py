"""N1.05 reconciler (P2 build-order item 2.5) — DERIVE ``content_indications[]`` from the
authoritative ``article_feeds`` membership plane.

This is the ONE sanctioned bulk writer of ``ArticleAIAnalysis.content_indications[]`` (the
plane1_array DERIVED cache): it sets each article's array to the sorted-distinct set of its
``article_feeds.feed_key`` memberships. mechanism #2 (r4-fleet-coordinator.md §2c): the
re-tag PROPOSES (``content_indications_proposed``, app/retag.py), the rule-matcher PROMOTES
to ``article_feeds`` (2.4), and THIS step DERIVEs the array — so the array is a pure cache,
never the membership truth.

Runs UNDER the coordinator: ``acquire_planes(['plane1_array'])`` + ``assert_holds_plane``
(the K3.01 write-mutex guard). Only articles that HAVE article_feeds rows are rewritten;
articles with no membership are left untouched (they have no registry membership to derive).
Idempotent — the ``IS DISTINCT FROM`` guard updates only rows whose array actually changes.

CUTOVER NOTE (NOT done here): making this the SOLE writer (deprecating the per-article
enrich write of content_indications in app/materiality.py, the mechanism-#2 carve-out) must
wait until the PROMOTE step (2.4) writes article_feeds at ingest — otherwise new articles
would have no article_feeds rows and DERIVE would empty their content_indications. Until
then the reconciler is run on-demand and is a set-no-op (proven by tests/test_zero_diff.py
+ tests/test_reconcile.py).
"""
from __future__ import annotations

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.fleet_coordinator import acquire_planes, assert_holds_plane, register_rewrite

_RECONCILE = "derive_content_indications"
_PLANE = "plane1_array"

_DERIVE = text(
    "UPDATE article_ai_analysis a "
    "SET content_indications = d.keys "
    # is_content is REQUIRED, not an optimisation. The content-qualified routing
    # semantic (revised 2026-06-17) makes content_indications the ABOUT-NESS set: a
    # shared source that merely SURFACES an article into a feed it is not about
    # writes is_content=false, and must not make that feed a content member.
    # Deriving from full membership instead re-introduces exactly the cross-feed leak
    # the semantic exists to prevent, and disagrees with tests/test_zero_diff.py, which
    # compares against the is_content subset. Measured on staging: article_feeds held
    # 5,755 keyword_rule surfacing rows against 2,130 content_scan rows, so the two
    # derivations are very far apart in practice.
    "FROM (SELECT article_id, array_agg(DISTINCT feed_key ORDER BY feed_key) AS keys "
    "      FROM article_feeds WHERE is_content GROUP BY article_id) d "
    "WHERE a.article_id = d.article_id "
    "  AND a.content_indications IS DISTINCT FROM d.keys"
)


def reconcile_content_indications(db: Session, *, requested_by: str | None = None,
                                  restore_point: str | None = None) -> dict:
    """DERIVE ``content_indications[]`` from ``article_feeds`` under the coordinator
    (plane1_array). Set-preserving + idempotent. Returns ``{"run_id", "rows", "status"}``
    (``rows`` = number of articles whose array was (re)written)."""
    run = register_rewrite(db, _RECONCILE, [_PLANE], requested_by=requested_by)
    db.execute(
        text(
            "INSERT INTO backfill_runs (name, status, restore_point, rows_done) "
            "VALUES (:n, 'running', :rp, 0) "
            "ON CONFLICT (name) DO UPDATE SET status='running', restore_point=:rp, "
            "rows_done=0, started_at=now(), updated_at=now()"
        ),
        {"n": _RECONCILE, "rp": restore_point},
    )
    db.commit()

    rows_done = 0
    try:
        with acquire_planes(db, run):
            assert_holds_plane(db, _PLANE)   # K3.01 guard: the array is written only here, under the lock
            res = db.execute(_DERIVE)
            rows_done = res.rowcount or 0
        db.commit()
    except Exception:
        db.rollback()
        db.execute(text("UPDATE backfill_runs SET status='failed', updated_at=now() WHERE name=:n"),
                   {"n": _RECONCILE})
        db.execute(text("UPDATE corpus_rewrite_runs SET state='failed' WHERE id=:id"), {"id": run.id})
        db.commit()
        raise

    db.execute(text("UPDATE backfill_runs SET status='done', rows_done=:n, updated_at=now() WHERE name=:bn"),
               {"n": rows_done, "bn": _RECONCILE})
    db.execute(text("UPDATE corpus_rewrite_runs SET state='done' WHERE id=:id"), {"id": run.id})
    db.commit()
    return {"run_id": run.id, "rows": rows_done, "status": "done"}

"""Membership-plane backfills (P2 build-order item 2.3) — seed the authoritative planes
from the legacy 1:1 columns, under the fleet coordinator.

These run UNDER ``fleet_coordinator.acquire_planes`` holding the plane's advisory lock,
call ``assert_holds_plane`` (the K3.01 write-mutex guard), and record a ``backfill_runs``
row as the N4.02 restore-point — the same discipline as the §B re-tag (``app/retag.py``).
They are ADDITIVE: they populate the new membership tables; nothing reads them for
authority yet (the PROMOTE/DERIVE switch lands in 2.4/2.5), so behavior is unchanged.
Idempotent via the tables' UNIQUE constraints, so re-running is safe.
"""
from __future__ import annotations

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.fleet_coordinator import acquire_planes, assert_holds_plane, register_rewrite

_TRIAL_BACKFILL = "trial_indications_1to1"
_TRIAL_PLANE = "plane3_trials"
_ARTICLE_BACKFILL = "article_feeds_content"
_ARTICLE_PLANE = "plane2_feeds"
_ORPHAN_CLEANUP = "cleanup_orphan_article_feeds"


def cleanup_orphan_article_feeds(db: Session, *, requested_by: str | None = None,
                                 restore_point: str | None = None) -> dict:
    """Delete dead ``article_feeds`` rows whose article no longer exists.

    ``article_feeds.article_id`` is a LOGICAL ref with no FK cascade (G22, the articles
    hypertable has a composite PK), so when an article is removed (retention chunk-drop,
    dedup) its membership rows are STRANDED. Such a row has no ``content_indications`` cache
    to reconcile (the N1.05 DERIVE's ``UPDATE … WHERE article_id`` finds no row), so it is
    pure dead data that would otherwise drift the zero-diff gate and inflate membership
    counts. This is a BULK plane write, so it runs UNDER the coordinator (``plane2_feeds``)
    + ``assert_holds_plane`` (K3.01 guard). Idempotent. Returns ``{"run_id","rows","status"}``.
    Interim hygiene until the N1.01 delete-saga cleans the planes on article delete."""
    run = register_rewrite(db, _ORPHAN_CLEANUP, [_ARTICLE_PLANE], requested_by=requested_by)
    db.execute(
        text(
            "INSERT INTO backfill_runs (name, status, restore_point, rows_done) "
            "VALUES (:n, 'running', :rp, 0) "
            "ON CONFLICT (name) DO UPDATE SET status='running', restore_point=:rp, "
            "rows_done=0, started_at=now(), updated_at=now()"
        ),
        {"n": _ORPHAN_CLEANUP, "rp": restore_point},
    )
    db.commit()

    rows_done = 0
    try:
        with acquire_planes(db, run):
            assert_holds_plane(db, _ARTICLE_PLANE)
            res = db.execute(text(
                "DELETE FROM article_feeds af "
                "WHERE NOT EXISTS (SELECT 1 FROM articles a WHERE a.id = af.article_id)"
            ))
            rows_done = res.rowcount or 0
        db.commit()
    except Exception:
        db.rollback()
        db.execute(text("UPDATE backfill_runs SET status='failed', updated_at=now() WHERE name=:n"),
                   {"n": _ORPHAN_CLEANUP})
        db.execute(text("UPDATE corpus_rewrite_runs SET state='failed' WHERE id=:id"), {"id": run.id})
        db.commit()
        raise

    db.execute(text("UPDATE backfill_runs SET status='done', rows_done=:n, updated_at=now() WHERE name=:bn"),
               {"n": rows_done, "bn": _ORPHAN_CLEANUP})
    db.execute(text("UPDATE corpus_rewrite_runs SET state='done' WHERE id=:id"), {"id": run.id})
    db.commit()
    return {"run_id": run.id, "rows": rows_done, "status": "done"}


_SOURCE_FEEDS_BACKFILL = "source_feeds_from_sources"


def backfill_source_feeds(db: Session, *, requested_by: str | None = None,
                          restore_point: str | None = None) -> dict:
    """Seed ``source_feeds`` (the N:M source↔feed config, P2-A3) from each Source's current
    single-valued binding: ``scrapegraph_config['feed_key']`` + every ``therapy_areas`` entry.

    FK-safe (``source_feeds.feed_key`` FKs ``therapy_areas.key`` — only existing registry keys
    are inserted), deduped via UNION + idempotent (``ON CONFLICT (source_id, feed_key) DO
    NOTHING``). ``enabled=true``; ``assigned_by`` is left NULL (it is a UUID analyst-id column,
    not a string marker — a backfilled link has no analyst).

    UNLIKE the article/trial backfills, ``source_feeds`` is SOURCE CONFIG, not an article/trial
    membership FLEET plane (it is not in ``PLANE_LOCK``), so this runs WITHOUT the coordinator
    lock — it is additive and nothing reads it for authority yet (P2-A4 switches the
    source→feed read to it, with a scrapegraph_config fallback). Records a ``backfill_runs``
    row as the restore-point. Returns ``{"run_id"=None, "rows", "status"}``."""
    db.execute(
        text(
            "INSERT INTO backfill_runs (name, status, restore_point, rows_done) "
            "VALUES (:n, 'running', :rp, 0) "
            "ON CONFLICT (name) DO UPDATE SET status='running', restore_point=:rp, "
            "rows_done=0, started_at=now(), updated_at=now()"
        ),
        {"n": _SOURCE_FEEDS_BACKFILL, "rp": restore_point},
    )
    db.commit()

    rows_done = 0
    try:
        res = db.execute(text(
            "INSERT INTO source_feeds (id, source_id, feed_key, enabled) "
            "SELECT gen_random_uuid(), x.source_id, x.fk, true FROM ("
            "  SELECT s.id AS source_id, upper(s.scrapegraph_config->>'feed_key') AS fk "
            "  FROM sources s WHERE s.scrapegraph_config->>'feed_key' IS NOT NULL "
            "  UNION "
            "  SELECT s.id AS source_id, upper(ta) AS fk "
            "  FROM sources s, unnest(s.therapy_areas) AS ta WHERE s.therapy_areas IS NOT NULL"
            ") x "
            # FK safety: only feed keys present in the registry (source_feeds.feed_key FK)
            "JOIN therapy_areas t ON t.key = x.fk "
            "ON CONFLICT (source_id, feed_key) DO NOTHING"
        ))
        rows_done = res.rowcount or 0
        db.commit()
    except Exception:
        db.rollback()
        db.execute(text("UPDATE backfill_runs SET status='failed', updated_at=now() WHERE name=:n"),
                   {"n": _SOURCE_FEEDS_BACKFILL})
        db.commit()
        raise

    db.execute(text("UPDATE backfill_runs SET status='done', rows_done=:n, updated_at=now() WHERE name=:bn"),
               {"n": rows_done, "bn": _SOURCE_FEEDS_BACKFILL})
    db.commit()
    return {"run_id": None, "rows": rows_done, "status": "done"}


_SURFACING_BACKFILL = "article_feeds_surfacing"


def backfill_surfacing_feeds(db: Session, *, article_ids=None, requested_by: str | None = None,
                             restore_point: str | None = None) -> dict:
    """B4a — the membership-expansion PREREQUISITE: seed ``article_feeds`` with each existing
    article's SURFACING feed (the scalar ``Article.feed_key``, set at crawl by the keyword rule /
    source binding) as a ``keyword_rule`` row, under the coordinator (``plane2_feeds``).

    WHY: when ``INGEST_NM_EXPAND`` flips, the feed readers JOIN ``article_feeds`` — but the EXISTING
    corpus holds ONLY ``content_scan`` (content) rows. So an article whose surfacing feed ∉
    ``content_indications`` would VANISH from its surfacing feed (no membership row for it). The B3
    attach only writes surfacing rows for NEW ingests; this backfills the existing corpus so those
    articles appear in BOTH their surfacing and content feeds after the flip.

    FK-safe (only registry keys land — ``article_feeds.feed_key`` FKs ``therapy_areas.key``).
    Idempotent + NON-DESTRUCTIVE: ``ON CONFLICT (article_id, feed_key) DO NOTHING`` so it NEVER
    overwrites an existing ``content_scan`` row — where the surfacing feed already equals a content
    feed, the row stays ``content_scan`` and no row is added; only the DIVERGENT surfacing feeds get
    new ``keyword_rule`` rows. ``matched_by='surfacing_backfill'``; carries the article's scalar
    ``keyword_priority``/``keyword_group``; ``matched_rule_id`` is NULL (Article doesn't store the
    originating rule id). ``DISTINCT ON (a.id) … ORDER BY a.id, a.scraped_at DESC`` picks one row per
    article id (the articles hypertable has a composite PK ``(id, scraped_at)``).

    ⚠ NOT gate-neutral standalone: it EXPANDS membership, so ``content_indications`` MUST be re-DERIVEd
    (``reconcile.reconcile_content_indications``) IMMEDIATELY after, or the zero-diff ARTICLE gate goes
    red (FULL membership ≠ content_indications for the divergent articles). Run ONLY in the B4 flip
    sequence: ``backfill_surfacing_feeds`` → ``reconcile_content_indications`` → flip the flag + restart.
    ``article_ids`` scopes the write (``None`` = whole corpus, the production call; a list = only those
    ids, used by the test to stay isolated from the live corpus so it cannot break the live gate).
    Returns ``{"run_id", "rows", "status"}``."""
    run = register_rewrite(db, _SURFACING_BACKFILL, [_ARTICLE_PLANE], requested_by=requested_by)
    db.execute(
        text(
            "INSERT INTO backfill_runs (name, status, restore_point, rows_done) "
            "VALUES (:n, 'running', :rp, 0) "
            "ON CONFLICT (name) DO UPDATE SET status='running', restore_point=:rp, "
            "rows_done=0, started_at=now(), updated_at=now()"
        ),
        {"n": _SURFACING_BACKFILL, "rp": restore_point},
    )
    db.commit()

    scoped = article_ids is not None
    rows_done = 0
    try:
        with acquire_planes(db, run):
            assert_holds_plane(db, _ARTICLE_PLANE)
            res = db.execute(text(
                "INSERT INTO article_feeds (id, article_id, feed_key, matched_by, routing_basis, "
                "  keyword_priority, keyword_group) "
                "SELECT gen_random_uuid(), x.id, x.fk, 'surfacing_backfill', 'keyword_rule', x.kp, x.kg "
                "FROM ("
                "  SELECT DISTINCT ON (a.id) a.id, upper(a.feed_key) AS fk, "
                "    a.keyword_priority AS kp, a.keyword_group AS kg "
                "  FROM articles a "
                "  WHERE a.feed_key IS NOT NULL"
                + (" AND a.id = ANY(CAST(:ids AS uuid[]))" if scoped else "")
                + "  ORDER BY a.id, a.scraped_at DESC"
                ") x "
                # FK safety: only feed keys present in the registry (article_feeds.feed_key FK)
                "JOIN therapy_areas ta ON ta.key = x.fk "
                "ON CONFLICT (article_id, feed_key) DO NOTHING"
            ), ({"ids": [str(i) for i in article_ids]} if scoped else {}))
            rows_done = res.rowcount or 0
        db.commit()
    except Exception:
        db.rollback()
        db.execute(text("UPDATE backfill_runs SET status='failed', updated_at=now() WHERE name=:n"),
                   {"n": _SURFACING_BACKFILL})
        db.execute(text("UPDATE corpus_rewrite_runs SET state='failed' WHERE id=:id"), {"id": run.id})
        db.commit()
        raise

    db.execute(text("UPDATE backfill_runs SET status='done', rows_done=:n, updated_at=now() WHERE name=:bn"),
               {"n": rows_done, "bn": _SURFACING_BACKFILL})
    db.execute(text("UPDATE corpus_rewrite_runs SET state='done' WHERE id=:id"), {"id": run.id})
    db.commit()
    return {"run_id": run.id, "rows": rows_done, "status": "done"}


def backfill_trial_indications(db: Session, *, requested_by: str | None = None,
                               restore_point: str | None = None) -> dict:
    """Seed ``trial_indications`` from the 1:1 ``landscape_trials.indication`` under the
    coordinator (``plane3_trials``). Set-based ``INSERT ... SELECT`` with ``ON CONFLICT
    (nct_id, indication) DO NOTHING`` so it is idempotent. ``source='landscape_1to1'``.

    Returns ``{"run_id", "rows", "status"}``. This is the trial-membership seed; making
    ``trial_indications`` authoritative for reads is a later step (2.5)."""
    run = register_rewrite(db, "backfill_trial_indications", [_TRIAL_PLANE], requested_by=requested_by)
    db.execute(
        text(
            "INSERT INTO backfill_runs (name, status, restore_point, rows_done) "
            "VALUES (:n, 'running', :rp, 0) "
            "ON CONFLICT (name) DO UPDATE SET status='running', restore_point=:rp, "
            "rows_done=0, started_at=now(), updated_at=now()"
        ),
        {"n": _TRIAL_BACKFILL, "rp": restore_point},
    )
    db.commit()

    rows_done = 0
    try:
        with acquire_planes(db, run):
            assert_holds_plane(db, _TRIAL_PLANE)   # K3.01 guard: refuse uncoordinated plane writes
            res = db.execute(text(
                "INSERT INTO trial_indications (id, nct_id, indication, source) "
                "SELECT gen_random_uuid(), nct_id, indication, 'landscape_1to1' "
                "FROM landscape_trials "
                "WHERE nct_id IS NOT NULL AND indication IS NOT NULL "
                "ON CONFLICT (nct_id, indication) DO NOTHING"
            ))
            rows_done = res.rowcount or 0
        db.commit()   # locks released; persist the seed
    except Exception:
        db.rollback()
        db.execute(text("UPDATE backfill_runs SET status='failed', updated_at=now() WHERE name=:n"),
                   {"n": _TRIAL_BACKFILL})
        db.execute(text("UPDATE corpus_rewrite_runs SET state='failed' WHERE id=:id"), {"id": run.id})
        db.commit()
        raise

    db.execute(text("UPDATE backfill_runs SET status='done', rows_done=:n, updated_at=now() WHERE name=:bn"),
               {"n": rows_done, "bn": _TRIAL_BACKFILL})
    db.execute(text("UPDATE corpus_rewrite_runs SET state='done' WHERE id=:id"), {"id": run.id})
    db.commit()
    return {"run_id": run.id, "rows": rows_done, "status": "done"}


def backfill_article_feeds(db: Session, *, requested_by: str | None = None,
                           restore_point: str | None = None) -> dict:
    """Seed ``article_feeds`` from ``ArticleAIAnalysis.content_indications`` under the
    coordinator (``plane2_feeds``). FK-safe — only indications present in ``therapy_areas``
    are inserted (``article_feeds.feed_key`` FKs the registry); deduped + idempotent via
    ``ON CONFLICT (article_id, feed_key) DO NOTHING``. ``routing_basis='content_scan'``.

    ADDITIVE: this seeds the article-membership plane from the current derived array; the
    rule-matcher PROMOTE (live writer, 2.4) and the N1.05 DERIVE (2.5) come later. Returns
    ``{"run_id", "rows", "status"}``."""
    run = register_rewrite(db, "backfill_article_feeds", [_ARTICLE_PLANE], requested_by=requested_by)
    db.execute(
        text(
            "INSERT INTO backfill_runs (name, status, restore_point, rows_done) "
            "VALUES (:n, 'running', :rp, 0) "
            "ON CONFLICT (name) DO UPDATE SET status='running', restore_point=:rp, "
            "rows_done=0, started_at=now(), updated_at=now()"
        ),
        {"n": _ARTICLE_BACKFILL, "rp": restore_point},
    )
    db.commit()

    rows_done = 0
    try:
        with acquire_planes(db, run):
            assert_holds_plane(db, _ARTICLE_PLANE)
            res = db.execute(text(
                "INSERT INTO article_feeds (id, article_id, feed_key, matched_by, routing_basis) "
                "SELECT gen_random_uuid(), x.article_id, x.ind, 'content_backfill', 'content_scan' "
                "FROM ("
                "  SELECT DISTINCT a.article_id, ind "
                "  FROM article_ai_analysis a "
                "  CROSS JOIN LATERAL unnest(a.content_indications) AS ind "
                "  WHERE a.content_indications IS NOT NULL AND a.article_id IS NOT NULL"
                ") x "
                # FK safety: only feed keys present in the registry (article_feeds.feed_key FK)
                "JOIN therapy_areas ta ON ta.key = x.ind "
                "ON CONFLICT (article_id, feed_key) DO NOTHING"
            ))
            rows_done = res.rowcount or 0
        db.commit()
    except Exception:
        db.rollback()
        db.execute(text("UPDATE backfill_runs SET status='failed', updated_at=now() WHERE name=:n"),
                   {"n": _ARTICLE_BACKFILL})
        db.execute(text("UPDATE corpus_rewrite_runs SET state='failed' WHERE id=:id"), {"id": run.id})
        db.commit()
        raise

    db.execute(text("UPDATE backfill_runs SET status='done', rows_done=:n, updated_at=now() WHERE name=:bn"),
               {"n": rows_done, "bn": _ARTICLE_BACKFILL})
    db.execute(text("UPDATE corpus_rewrite_runs SET state='done' WHERE id=:id"), {"id": run.id})
    db.commit()
    return {"run_id": run.id, "rows": rows_done, "status": "done"}

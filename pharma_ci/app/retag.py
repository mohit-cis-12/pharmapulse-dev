"""§B corpus re-tag backfill (P1, build-order item 1.10 / G2 ``retag_corpus_mondo.py``).

Re-derives each article's content indications from the *current* registry keyword
vocabulary + ontology and writes them to ``article_ai_analysis.content_indications_proposed``
— the PROPOSE staging column at the heart of mechanism #2.

PLANE AUTHORITY (mechanism #2, supersession §3 / r4-fleet-coordinator.md §2c):
- This BULK path writes ``content_indications_proposed`` ONLY. It NEVER writes
  ``content_indications`` directly — that live array is the DERIVED cache, written
  only by the single-row enrich at ingest (the carve-out) and, later, by the N1.05
  DERIVE step after the rule-matcher PROMOTES ``content_indications_proposed`` into
  ``article_feeds`` (the membership authority, P2). A direct bulk ``content_indications =``
  write is the failure this mechanism exists to prevent.
- It runs UNDER the fleet coordinator: a ``corpus_rewrite_runs`` row is registered for
  the ``plane1_array`` plane and ``acquire_planes`` holds that plane's advisory lock for
  the whole sweep; ``assert_holds_plane`` guards the bulk write so it can never run
  outside a coordinated run (the K3.01 write-mutex guard). The maintenance-window
  orchestrator + batched-commit lock-continuity land in P4-B12′; for P1 the sweep is a
  single transaction under the lock (fine at staging corpus size).

A ``backfill_runs`` row (name ``re_tag_mondo``) records the run as the N4.02 restore
point / resumable checkpoint. MONDO vendoring (B1-B3) is deferred; the seeded ontology
+ registry keyword terms cover the enabled indications, so the re-tag runs today.

    docker compose -p pharmaci_staging run --rm --no-deps api python -c \
        "from app.database import SessionLocal; from app.retag import run_retag; \
         print(run_retag(SessionLocal()))"
"""
from __future__ import annotations

from sqlalchemy import String, bindparam, text
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import Session

from app import materiality
from app.fleet_coordinator import acquire_planes, assert_holds_plane, register_rewrite

_BACKFILL_NAME = "re_tag_mondo"
_PLANE = "plane1_array"

# Bind the Python list as a Postgres TEXT[] (raw SQL doesn't know the column type).
_UPDATE = text(
    "UPDATE article_ai_analysis SET content_indications_proposed = :tags WHERE id = :id"
).bindparams(bindparam("tags", type_=ARRAY(String)))


def run_retag(db: Session, *, requested_by: str | None = None, restore_point: str | None = None) -> dict:
    """Re-tag the whole corpus's ``content_indications_proposed`` under the coordinator.

    Returns ``{"run_id", "rows", "status"}``. PROPOSE-only: the live
    ``content_indications`` array is never touched (mechanism #2)."""
    run = register_rewrite(db, "retag_full", [_PLANE], requested_by=requested_by)  # commits the queued row
    db.execute(
        text(
            "INSERT INTO backfill_runs (name, status, restore_point, rows_done) "
            "VALUES (:n, 'running', :rp, 0) "
            "ON CONFLICT (name) DO UPDATE SET status='running', restore_point=:rp, "
            "rows_done=0, started_at=now(), updated_at=now()"
        ),
        {"n": _BACKFILL_NAME, "rp": restore_point},
    )
    db.commit()

    rows_done = 0
    try:
        with acquire_planes(db, run):
            assert_holds_plane(db, _PLANE)   # K3.01 guard: refuse to write the plane uncoordinated
            corpus = db.execute(
                text(
                    "SELECT a.id AS aid, art.title AS title, art.cleaned_text AS body "
                    "FROM article_ai_analysis a "
                    "JOIN articles art ON art.id = a.article_id "
                    "ORDER BY a.id"
                )
            ).mappings().all()
            for row in corpus:
                # content-derived tags from the CURRENT registry vocab (∩ enabled);
                # [] = off-topic is a valid proposal (clears a stale tag).
                tags = materiality.content_indications(db, row["title"], row["body"])
                db.execute(_UPDATE, {"tags": tags, "id": str(row["aid"])})
                rows_done += 1
        # Locks are released; persist the PROPOSE writes (single txn for P1).
        db.commit()
    except Exception:
        db.rollback()
        db.execute(
            text("UPDATE backfill_runs SET status='failed', updated_at=now() WHERE name=:n"),
            {"n": _BACKFILL_NAME},
        )
        db.execute(text("UPDATE corpus_rewrite_runs SET state='failed' WHERE id=:id"), {"id": run.id})
        db.commit()
        raise

    db.execute(
        text("UPDATE backfill_runs SET status='done', rows_done=:n, updated_at=now() WHERE name=:bn"),
        {"n": rows_done, "bn": _BACKFILL_NAME},
    )
    db.execute(text("UPDATE corpus_rewrite_runs SET state='done' WHERE id=:id"), {"id": run.id})
    db.commit()
    return {"run_id": run.id, "rows": rows_done, "status": "done"}

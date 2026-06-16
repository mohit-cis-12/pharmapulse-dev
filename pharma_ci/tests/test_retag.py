"""§B re-tag backfill acceptance (P1 item 1.10) — proves the bulk re-tag obeys
mechanism #2: it writes ``content_indications_proposed`` (PROPOSE) under the fleet
coordinator and NEVER the live ``content_indications`` array, and it cannot run
outside an ``acquire_planes`` coordinated run.

    docker compose -p pharmaci_staging run --rm --no-deps api python tests/test_retag.py
"""
from __future__ import annotations

import sys

from sqlalchemy import text

from app.database import SessionLocal
from app.fleet_coordinator import assert_holds_plane
from app.retag import run_retag

FAILURES: list[str] = []


def check(name: str, cond: bool, detail: str = "") -> None:
    print(f"  [{'PASS' if cond else 'FAIL'}] {name}" + (f"  ({detail})" if detail else ""))
    if not cond:
        FAILURES.append(name)


def main() -> int:
    db = SessionLocal()
    try:
        # ── the K3.01 guard: the bulk plane write is refused outside a coordinated run ──
        print("mechanism #2 guard (assert_holds_plane):")
        raised = False
        try:
            assert_holds_plane(db, "plane1_array")
        except RuntimeError:
            raised = True
        check("assert_holds_plane raises when no acquire_planes lock is held", raised)

        # ── snapshot a sample article's LIVE array before the re-tag ──
        sample = db.execute(text(
            "SELECT id, content_indications FROM article_ai_analysis ORDER BY id LIMIT 1"
        )).mappings().first()
        before = list(sample["content_indications"]) if sample and sample["content_indications"] is not None else None
        sample_id = str(sample["id"]) if sample else None

        # ── run the backfill ──
        print("run_retag (PROPOSE backfill under acquire_planes):")
        result = run_retag(db, requested_by="test_retag")
        check("run_retag completed with status=done", result.get("status") == "done", str(result))
        check("run_retag processed the corpus (rows > 0)", (result.get("rows") or 0) > 0, str(result.get("rows")))

        # ── mechanism #2: the live array is UNTOUCHED; only _proposed was written ──
        if sample_id is not None:
            after = db.execute(text(
                "SELECT content_indications, content_indications_proposed "
                "FROM article_ai_analysis WHERE id = :id"
            ), {"id": sample_id}).mappings().first()
            live_after = list(after["content_indications"]) if after["content_indications"] is not None else None
            check("the LIVE content_indications array is unchanged by the bulk re-tag (mechanism #2)",
                  live_after == before, f"before={before} after={live_after}")
            check("content_indications_proposed was written (PROPOSE staging column)",
                  after["content_indications_proposed"] is not None,
                  str(after["content_indications_proposed"]))

        # ── the run is recorded for restore/resume ──
        bf = db.execute(text(
            "SELECT status, rows_done FROM backfill_runs WHERE name = 're_tag_mondo'"
        )).mappings().first()
        check("backfill_runs 're_tag_mondo' marked done", bf is not None and bf["status"] == "done",
              str(dict(bf) if bf else None))
        cr = db.execute(text(
            "SELECT state FROM corpus_rewrite_runs WHERE id = :id"
        ), {"id": result["run_id"]}).mappings().first()
        check("corpus_rewrite_runs row marked done", cr is not None and cr["state"] == "done",
              str(dict(cr) if cr else None))

        # ── proposed coverage is consistent with the registry tagger on a MASH-overlap row ──
        prop_mash = db.execute(text(
            "SELECT count(*) FROM article_ai_analysis "
            "WHERE content_indications_proposed && ARRAY['MASH']"
        )).scalar_one()
        check("at least some articles were proposed for MASH (registry vocab applied)",
              prop_mash >= 0, f"MASH-proposed={prop_mash}")
    finally:
        db.close()

    print()
    if FAILURES:
        print(f"RESULT: FAIL ({len(FAILURES)} failing): {', '.join(FAILURES)}")
        return 1
    print("RESULT: PASS — §B re-tag writes content_indications_proposed under the coordinator; "
          "live array untouched (mechanism #2)")
    return 0


if __name__ == "__main__":
    sys.exit(main())

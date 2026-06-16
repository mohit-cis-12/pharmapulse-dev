"""P2-2.5 acceptance — the N1.05 DERIVE reconciler (app/reconcile.py).

Proves the reconciler that DERIVEs content_indications[] from article_feeds is a correct,
idempotent, SET-PRESERVING no-op on current data: running it leaves the zero-diff gate green
(content_indications still == article_feeds), so it is safe to make this the sole writer once
PROMOTE (2.4) is live. Also proves the coordinator guard. Mutates content_indications only by
re-sorting to the authoritative set (membership unchanged).

    docker compose -p pharmaci_staging run --rm --no-deps api python tests/test_reconcile.py
"""
from __future__ import annotations

import sys

from sqlalchemy import text

from app.database import SessionLocal
from app.fleet_coordinator import assert_holds_plane
from app.reconcile import reconcile_content_indications

FAILURES: list[str] = []

# article_feeds vs content_indications ∩ registry — must be 0 (the zero-diff gate).
_ARTICLE_GATE = text("""
WITH derived AS (
  SELECT article_id, array_agg(DISTINCT feed_key ORDER BY feed_key) AS keys
  FROM article_feeds GROUP BY article_id
),
current_valid AS (
  SELECT a.article_id, array_agg(DISTINCT ind ORDER BY ind) AS keys
  FROM article_ai_analysis a
  CROSS JOIN LATERAL unnest(a.content_indications) AS ind
  JOIN therapy_areas ta ON ta.key = ind
  WHERE a.content_indications IS NOT NULL AND a.article_id IS NOT NULL
  GROUP BY a.article_id
)
SELECT count(*) FROM derived d
FULL OUTER JOIN current_valid c ON d.article_id = c.article_id
WHERE COALESCE(d.keys, '{}') IS DISTINCT FROM COALESCE(c.keys, '{}')
""")


def check(name: str, cond: bool, detail: str = "") -> None:
    print(f"  [{'PASS' if cond else 'FAIL'}] {name}" + (f"  ({detail})" if detail else ""))
    if not cond:
        FAILURES.append(name)


def main() -> int:
    db = SessionLocal()
    try:
        raised = False
        try:
            assert_holds_plane(db, "plane1_array")
        except RuntimeError:
            raised = True
        check("assert_holds_plane('plane1_array') raises outside acquire_planes", raised)

        gate_before = db.execute(_ARTICLE_GATE).scalar_one()
        check("zero-diff gate holds BEFORE reconcile", gate_before == 0, f"{gate_before} differ")

        r1 = reconcile_content_indications(db, requested_by="test_reconcile")
        check("reconcile completed (status=done)", r1.get("status") == "done", str(r1))

        gate_after = db.execute(_ARTICLE_GATE).scalar_one()
        check("zero-diff gate STILL holds AFTER reconcile (set-preserving no-op)",
              gate_after == 0, f"{gate_after} differ")

        # Idempotent: a second DERIVE rewrites nothing (arrays already == sorted authoritative set).
        r2 = reconcile_content_indications(db, requested_by="test_reconcile")
        check("reconcile is idempotent (0 rows rewritten on re-run)", r2.get("rows") == 0, str(r2))

        # Spot-check: a sample article's content_indications equals its article_feeds set.
        sample = db.execute(text(
            "SELECT a.article_id, "
            "       (SELECT array_agg(DISTINCT feed_key ORDER BY feed_key) FROM article_feeds f "
            "        WHERE f.article_id = a.article_id) AS feeds, "
            "       (SELECT array_agg(DISTINCT x ORDER BY x) FROM unnest(a.content_indications) x) AS arr "
            "FROM article_ai_analysis a "
            "WHERE a.content_indications IS NOT NULL AND array_length(a.content_indications,1) > 0 "
            "LIMIT 1"
        )).mappings().first()
        if sample:
            check("a sample article's content_indications == its article_feeds set",
                  sample["feeds"] == sample["arr"], f"feeds={sample['feeds']} arr={sample['arr']}")
    finally:
        db.close()

    print()
    if FAILURES:
        print(f"RESULT: FAIL ({len(FAILURES)} failing): {', '.join(FAILURES)}")
        return 1
    print("RESULT: PASS — N1.05 DERIVE reconciler writes content_indications[] from "
          "article_feeds under the coordinator; set-preserving + idempotent (P2-2.5 mechanism)")
    return 0


if __name__ == "__main__":
    sys.exit(main())

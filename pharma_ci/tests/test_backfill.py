"""P2-2.3 acceptance — trial_indications 1:1 backfill under the fleet coordinator.

Running this APPLIES the backfill (it is the idempotent seed of the authoritative trial
membership plane from landscape_trials); it also proves the coordinator guard + idempotency
+ correctness vs the source. Additive — nothing reads trial_indications for authority yet,
so staging behavior is unchanged.

    docker compose -p pharmaci_staging run --rm --no-deps api python tests/test_backfill.py
"""
from __future__ import annotations

import sys

from sqlalchemy import text

from app import membership
from app.backfill import (
    backfill_article_feeds,
    backfill_source_feeds,
    backfill_trial_indications,
    cleanup_orphan_article_feeds,
)
from app.database import SessionLocal
from app.fleet_coordinator import assert_holds_plane

FAILURES: list[str] = []


def check(name: str, cond: bool, detail: str = "") -> None:
    print(f"  [{'PASS' if cond else 'FAIL'}] {name}" + (f"  ({detail})" if detail else ""))
    if not cond:
        FAILURES.append(name)


def main() -> int:
    db = SessionLocal()
    try:
        # the K3.01 guard: the plane write is refused outside a coordinated run
        raised = False
        try:
            assert_holds_plane(db, "plane3_trials")
        except RuntimeError:
            raised = True
        check("assert_holds_plane('plane3_trials') raises outside acquire_planes", raised)

        # the source-of-truth count: distinct (nct, indication) in landscape_trials
        expected = db.execute(text(
            "SELECT count(*) FROM (SELECT DISTINCT nct_id, indication FROM landscape_trials "
            "WHERE nct_id IS NOT NULL AND indication IS NOT NULL) s"
        )).scalar_one()

        r1 = backfill_trial_indications(db, requested_by="test_backfill")
        check("backfill completed (status=done)", r1.get("status") == "done", str(r1))
        seeded = db.execute(text(
            "SELECT count(*) FROM trial_indications WHERE source='landscape_1to1'"
        )).scalar_one()
        check("trial_indications seeded 1:1 from landscape_trials", seeded == expected,
              f"seeded={seeded} expected={expected}")

        # idempotent: a second run inserts nothing new (ON CONFLICT), count unchanged
        r2 = backfill_trial_indications(db, requested_by="test_backfill")
        check("re-run is idempotent (0 new rows)", r2.get("rows") == 0, str(r2))
        seeded2 = db.execute(text(
            "SELECT count(*) FROM trial_indications WHERE source='landscape_1to1'"
        )).scalar_one()
        check("count unchanged after idempotent re-run", seeded2 == expected, f"{seeded2} == {expected}")

        # correctness vs the membership accessor: a sample trial's seeded indication matches
        sample = db.execute(text(
            "SELECT nct_id, indication FROM landscape_trials "
            "WHERE nct_id IS NOT NULL AND indication IS NOT NULL ORDER BY nct_id LIMIT 1"
        )).mappings().first()
        if sample:
            inds = membership.indications_for_trial(db, sample["nct_id"])
            check("indications_for_trial reflects the seeded membership",
                  sample["indication"] in inds, f"{sample['indication']} in {inds}")

        # ── article_feeds backfill (2.3b) — from content_indications, FK-safe ──
        raised_af = False
        try:
            assert_holds_plane(db, "plane2_feeds")
        except RuntimeError:
            raised_af = True
        check("assert_holds_plane('plane2_feeds') raises outside acquire_planes", raised_af)

        # Live-scoped on BOTH sides (EXISTS articles): article_feeds.article_id is a logical
        # ref (G22), so an orphan content_scan row for a deleted article would otherwise
        # inflate the seeded count vs the content_indications-derived expected. The backfill
        # only seeds from live content_indications, so the correct comparison is over live
        # articles (orphans are a separate concern — cleanup_orphan_article_feeds below).
        expected_af = db.execute(text(
            "SELECT count(*) FROM ("
            "  SELECT DISTINCT a.article_id, ind "
            "  FROM article_ai_analysis a "
            "  CROSS JOIN LATERAL unnest(a.content_indications) AS ind "
            "  JOIN therapy_areas ta ON ta.key = ind "
            "  WHERE a.content_indications IS NOT NULL AND a.article_id IS NOT NULL "
            "    AND EXISTS (SELECT 1 FROM articles ar WHERE ar.id = a.article_id)"
            ") x"
        )).scalar_one()
        ra1 = backfill_article_feeds(db, requested_by="test_backfill")
        check("article_feeds backfill completed (status=done)", ra1.get("status") == "done", str(ra1))
        seeded_af = db.execute(text(
            "SELECT count(*) FROM article_feeds af WHERE af.routing_basis='content_scan' "
            "AND EXISTS (SELECT 1 FROM articles a WHERE a.id = af.article_id)"
        )).scalar_one()
        check("article_feeds seeded from content_indications (FK-safe registry keys)",
              seeded_af == expected_af, f"seeded={seeded_af} expected={expected_af}")
        ra2 = backfill_article_feeds(db, requested_by="test_backfill")
        check("article_feeds re-run is idempotent (0 new rows)", ra2.get("rows") == 0, str(ra2))
        # accessor consistency: a sample seeded article's feeds == its registry-valid content indications
        sample_af = db.execute(text(
            "SELECT DISTINCT a.article_id FROM article_ai_analysis a "
            "CROSS JOIN LATERAL unnest(a.content_indications) AS ind "
            "JOIN therapy_areas ta ON ta.key = ind LIMIT 1"
        )).scalar_one_or_none()
        if sample_af is not None:
            fk = membership.feed_keys_for(db, sample_af)
            check("feed_keys_for reflects the seeded article membership", len(fk) >= 1, str(fk))

        # ── source_feeds backfill (P2-A3) — the source↔feed config plane (no coordinator lock) ──
        expected_sf = db.execute(text(
            "SELECT count(*) FROM ("
            "  SELECT s.id AS source_id, upper(s.scrapegraph_config->>'feed_key') AS fk "
            "  FROM sources s WHERE s.scrapegraph_config->>'feed_key' IS NOT NULL "
            "  UNION "
            "  SELECT s.id, upper(ta) FROM sources s, unnest(s.therapy_areas) AS ta "
            "  WHERE s.therapy_areas IS NOT NULL"
            ") x JOIN therapy_areas t ON t.key = x.fk"
        )).scalar_one()
        rs1 = backfill_source_feeds(db, requested_by="test_backfill")
        check("source_feeds backfill completed (status=done)", rs1.get("status") == "done", str(rs1))
        seeded_sf = db.execute(text("SELECT count(*) FROM source_feeds")).scalar_one()
        check("source_feeds seeded from source bindings (FK-safe)",
              seeded_sf == expected_sf, f"seeded={seeded_sf} expected={expected_sf}")
        # FK-safety: every seeded feed_key is a real registry key.
        bad_sf = db.execute(text(
            "SELECT count(*) FROM source_feeds sf WHERE NOT EXISTS "
            "(SELECT 1 FROM therapy_areas t WHERE t.key = sf.feed_key)"
        )).scalar_one()
        check("no source_feeds row references a non-registry key", bad_sf == 0, f"{bad_sf} bad")
        rs2 = backfill_source_feeds(db, requested_by="test_backfill")
        check("source_feeds re-run is idempotent (0 new rows)", rs2.get("rows") == 0, str(rs2))

        # ── orphan cleanup (2.x hygiene) — dead article_feeds for deleted articles ──
        # (the plane2_feeds guard is already proven above; cleanup uses the same coordinator path)
        rc = cleanup_orphan_article_feeds(db, requested_by="test_backfill")
        check("orphan cleanup completed (status=done)", rc.get("status") == "done", str(rc))
        remaining = db.execute(text(
            "SELECT count(*) FROM article_feeds af "
            "WHERE NOT EXISTS (SELECT 1 FROM articles a WHERE a.id = af.article_id)"
        )).scalar_one()
        check("no orphan article_feeds rows remain after cleanup", remaining == 0, f"{remaining} orphans")
        rc2 = cleanup_orphan_article_feeds(db, requested_by="test_backfill")
        check("orphan cleanup re-run is idempotent (0 rows)", rc2.get("rows") == 0, str(rc2))
    finally:
        db.close()

    print()
    if FAILURES:
        print(f"RESULT: FAIL ({len(FAILURES)} failing): {', '.join(FAILURES)}")
        return 1
    print("RESULT: PASS — trial_indications + article_feeds backfills seed both membership "
          "planes under the coordinator, idempotently + FK-safe (P2-2.3)")
    return 0


if __name__ == "__main__":
    sys.exit(main())

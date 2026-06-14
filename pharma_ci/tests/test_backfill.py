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
from app.backfill import backfill_trial_indications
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
    finally:
        db.close()

    print()
    if FAILURES:
        print(f"RESULT: FAIL ({len(FAILURES)} failing): {', '.join(FAILURES)}")
        return 1
    print("RESULT: PASS — trial_indications backfill seeds the plane under the coordinator, "
          "idempotently (P2-2.3)")
    return 0


if __name__ == "__main__":
    sys.exit(main())

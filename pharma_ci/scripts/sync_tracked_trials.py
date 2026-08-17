"""Put the trials an analyst explicitly tracks into the landscape — by ID, not by search.

The landscape is populated only by `fetch_landscape_studies`, a CONDITION query that keeps
interventional Phase 1-4 studies, sorted by last-update, capped at 200. That is the right tool for
DISCOVERY and the wrong one for a trial someone has named on a worksheet. Measured on production
2026-08-17: **107 of the 142 trials on the KRAS workbook existed in no landscape table at all**,
and there are four independent ways to lose one — observational study type, no phase at all
(an expanded-access programme scores 0 and the query path keeps only >= 1), position beyond the
200 most-recently-updated, or a condition that simply does not match the indication's query.

So the analyst's list becomes a first-class input, the same argument that made those IDs
first-class keyword rules: **whether a tracked trial appears must not depend on whether a search
happens to return it.**

Reads the same `trial_ids.csv` a pack already carries, so one file drives both the alert rules
(`load_trial_id_rules.py`) and landscape membership.

    python scripts/sync_tracked_trials.py KRAS packs/KRAS/trial_ids.csv
    python scripts/sync_tracked_trials.py KRAS packs/KRAS/trial_ids.csv --apply

Dry run by default. **Strictly additive**: a trial the landscape already holds is reported and
left untouched, never relabelled — `landscape_trials.indication` is a single 1:1 column, so
rewriting it would move a KRAS_PDAC trial off its child feed.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import text  # noqa: E402

from app.database import SessionLocal  # noqa: E402
from app.indications import get_enabled_keys  # noqa: E402
from scripts.load_trial_id_rules import read_rows  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("feed_key")
    ap.add_argument("csv_path", help="a pack's trial_ids.csv")
    ap.add_argument("--apply", action="store_true", help="write. Omit for a dry run (default).")
    ap.add_argument("--no-propagate", action="store_true",
                    help="skip the trial_indications seed (you almost never want this)")
    args = ap.parse_args()

    feed = args.feed_key.strip().upper()
    path = Path(args.csv_path)
    if not path.exists():
        print(f"sync_tracked_trials: file not found: {path}")
        return 2
    rows, bad = read_rows(path)
    ids = [r["trial_id"] for r in rows]

    print(f"\nsync_tracked_trials — feed {feed}"
          f"   [{'APPLY' if args.apply else 'DRY RUN — nothing written'}]\n")
    print(f"  {len(ids)} tracked trial ID(s) in {path.name}")
    if bad:
        print(f"  {len(bad)} rejected as malformed:")
        for b in bad[:5]:
            print(f"    - {b}")

    with SessionLocal() as db:
        if feed not in {k.upper() for k in get_enabled_keys(db)}:
            print(f"  [REFUSED] {feed} is not a registered indication.\n")
            return 2

        present = {r[0] for r in db.execute(text(
            "SELECT nct_id FROM landscape_trials WHERE nct_id = ANY(:ids)"), {"ids": ids})}
        scoped = {r[0] for r in db.execute(text(
            "SELECT nct_id FROM trial_indications WHERE nct_id = ANY(:ids) "
            "AND indication LIKE :pat"), {"ids": ids, "pat": feed.split("_")[0] + "%"})}
        print(f"\n  already in landscape_trials      : {len(present)}")
        print(f"  already scoped to a {feed.split('_')[0]}* feed : {len(scoped)}")
        print(f"  MISSING from the landscape       : {len(ids) - len(present)}   <- what this fixes")

        if not args.apply:
            print("\n  Re-run with --apply to fetch them by ID and seed the landscape.\n")
            return 0

        from app.clinicaltrials_landscape import sync_trial_ids
        res = sync_trial_ids(db, feed, ids, propagate=not args.no_propagate)
        print(f"\n  requested={res['requested']}  fetched={res['fetched']}  "
              f"added={res['added']}  propagated={res['propagated']}")
        if res["missing"]:
            # Never swallowed: CT.gov not returning an ID means a typo on the worksheet or a
            # withdrawn record, and both are things a human has to decide about.
            print(f"  {len(res['missing'])} ID(s) CT.gov did not return "
                  f"(typo, or withdrawn): {', '.join(res['missing'][:10])}"
                  + (" …" if len(res["missing"]) > 10 else ""))
        # DISTINCT: trial_indications is an N:M plane, so one trial tracked under both KRAS and
        # KRAS_PDAC is two rows. Counting rows printed "151 of 142", which is nonsense.
        after = db.execute(text(
            "SELECT count(DISTINCT nct_id) FROM trial_indications WHERE nct_id = ANY(:ids)"),
            {"ids": ids}).scalar()
        rows_n = db.execute(text(
            "SELECT count(1) FROM trial_indications WHERE nct_id = ANY(:ids)"), {"ids": ids}).scalar()
        print(f"  tracked trials now visible via trial_indications: {after} of {len(ids)} "
              f"({rows_n} membership rows — a trial can sit under a parent AND a child feed)")
        print("  (trial_indications is what the API, entitlements and scope gateway read —")
        print("   a populated landscape with empty propagation shows a client zero trials.)\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())

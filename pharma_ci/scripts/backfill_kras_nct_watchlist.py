# INIT-CHAIN: no — an operator tool. It makes ~1-3 outbound CT.gov calls per trial across
# 142 trials, so running it on every container boot would hammer CT.gov for no gain. It is
# run once from scripts/kras_config/README.md's apply sequence and then on a documented
# cadence; it is idempotent, so re-running only picks up new version bumps.
"""Backfill: scrape CT.gov record history for every trial on the KRAS curated watchlist.

The client hand-curated ~142 NCT ids across the two sheets of ``Keywords.xlsx``. Those
are trials to WATCH by identity, which is a different thing from the disease-boolean
``ct_gov_query`` landscape sync each KRAS child feed runs: a trial whose registry text
does not literally match the boolean is simply absent from ``landscape_trials``, and
therefore invisible to the scheduled ``detect_trial_changes`` sweep, no matter how
important it is to the client.

This pass closes that gap. It reads the watchlist file and asks CT.gov for each study's
version history directly by NCT id — no search, no dependency on the trial having been
captured as an article or synced into the landscape first.

Idempotent: ``trial_changes`` is keyed ``(nct, field, version_to)``, so re-running writes
no duplicates. Safe (and intended) to re-run on a cadence to pick up new version bumps on
these specific trials.

    docker compose exec api python scripts/backfill_kras_nct_watchlist.py
    docker compose exec api python scripts/backfill_kras_nct_watchlist.py --limit 20
    docker compose exec api python scripts/backfill_kras_nct_watchlist.py --dry-run

Hits CT.gov's per-study history endpoint (~1-3 calls/trial), throttled.
"""
from __future__ import annotations

import argparse
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.database import SessionLocal  # noqa: E402
from app.trial_change_feed import compute_changes_for_trial  # noqa: E402

DEFAULT_WATCHLIST = Path(__file__).resolve().parent / "kras_config" / "kras_nct_watchlist.txt"
FEED_KEY = "KRAS"
_NCT_RE = re.compile(r"^NCT\d{8}$")


def read_watchlist(path: Path) -> list[str]:
    """One NCT id per line; ``#`` comments and blanks skipped. De-duplicated, ordered."""
    seen: set[str] = set()
    out: list[str] = []
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip().upper()
        if not line or line.startswith("#"):
            continue
        if not _NCT_RE.match(line):
            print(f"  skipping malformed id: {raw.strip()!r}")
            continue
        if line not in seen:
            seen.add(line)
            out.append(line)
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--watchlist", type=Path, default=DEFAULT_WATCHLIST,
                    help=f"path to the NCT id list (default: {DEFAULT_WATCHLIST.name})")
    ap.add_argument("--feed-key", default=FEED_KEY,
                    help="indication tag written onto the detected changes")
    ap.add_argument("--limit", type=int, default=None,
                    help="cap on number of trials (default: the whole list)")
    ap.add_argument("--sleep", type=float, default=0.3,
                    help="seconds between trials (be polite to CT.gov)")
    ap.add_argument("--dry-run", action="store_true",
                    help="parse and report the watchlist without calling CT.gov")
    args = ap.parse_args()

    if not args.watchlist.exists():
        print(f"backfill_kras_nct_watchlist: no watchlist at {args.watchlist}")
        return 2

    ncts = read_watchlist(args.watchlist)
    if args.limit:
        ncts = ncts[: args.limit]
    if not ncts:
        print("backfill_kras_nct_watchlist: watchlist is empty — nothing to do.")
        return 0

    if args.dry_run:
        print(f"backfill_kras_nct_watchlist: {len(ncts)} trial(s) would be checked "
              f"(dry run, no CT.gov calls). First 5: {', '.join(ncts[:5])}")
        return 0

    print(f"Scraping CT.gov history for {len(ncts)} watchlist trial(s) "
          f"[{args.feed_key}]…", flush=True)
    total = 0
    changed = 0
    with SessionLocal() as db:
        for i, nct in enumerate(ncts, 1):
            n = compute_changes_for_trial(db, nct, indication=args.feed_key)
            total += n
            if n:
                changed += 1
                print(f"  [{i}/{len(ncts)}] {nct}: +{n} change(s)", flush=True)
            time.sleep(args.sleep)
    print(
        f"Done. {changed}/{len(ncts)} watchlist trials had material history; "
        f"{total} new change row(s) written.",
        flush=True,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

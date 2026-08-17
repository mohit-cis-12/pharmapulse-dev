"""Give back the health of sources that OUR bugs marked dead.

`workers/crawl_tasks.crawl_source` used to charge every exception to the publisher. A crash in our
own code therefore looked identical to a site being down, and the cost compounded: the source was
marked `failed`, dropped out of the active dispatch rotation, backed off by
`_recovery_backoff_hours` (14 consecutive failures -> a WEEKLY probe), and queued for LLM-driven
repair by `app/source_repair.py`. Measured on production 2026-08-17:

    AbbVie News Center (allergan)   status=failed    consecutive_failures=14   feed SCZ
    Investors | Amgen Inc.          status=degraded  consecutive_failures=4    BC_HRP ES_SCLC

from `Type 'NoneType' cannot be serialized.` — lxml, on the listing path. Neither site was down.

The attribution fix stops this happening again; it cannot undo the damage already recorded. This
script does that, and ONLY that.

    python scripts/heal_internal_failures.py            # dry run (default)
    python scripts/heal_internal_failures.py --apply
    python scripts/heal_internal_failures.py --days 14 --apply

**A source qualifies only when EVERY failed run in the window was internal.** One genuine remote
failure disqualifies it — so a site that is really dead is never quietly put back into rotation,
and the dead-source list under human curation stays trustworthy. `paused` is never touched: that
status means an operator said stop.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import text  # noqa: E402

from app.database import SessionLocal  # noqa: E402
from app.models.source import SourceStatus  # noqa: E402
from app.monitoring import classify  # noqa: E402

#: Signatures of a fault that is unambiguously OURS. Rows written before the attribution fix have
#: no `INTERNAL ` prefix, so the historical ones are matched by what they actually said.
_INTERNAL_SIGNATURES = (
    "INTERNAL ",                      # written by crawl_source from now on
    "cannot be serialized",           # lxml etree.tostring(None)
    "StringDataRightTruncation",      # a value past its column width
    "psycopg2.errors",                # any driver-level error reaching the handler
)


def _is_internal(err: str | None) -> bool:
    e = err or ""
    return any(sig in e for sig in _INTERNAL_SIGNATURES)


def find_candidates(db, days: int) -> tuple[list[dict], list[dict]]:
    """(healable, disqualified). Disqualified rows are RETURNED, not dropped — the whole point is
    to be able to see that a source was considered and why it was left alone."""
    rows = db.execute(text(f"""
        SELECT s.id, s.name, s.url, cast(s.status as text), s.consecutive_failures,
               (SELECT string_agg(DISTINCT sf.feed_key, ' ') FROM source_feeds sf
                WHERE sf.source_id = s.id) AS feeds
        FROM sources s
        WHERE s.status IN ('failed', 'degraded')
        ORDER BY s.consecutive_failures DESC
    """)).all()

    healable, blocked = [], []
    for sid, name, url, status, cf, feeds in rows:
        errs = [r[0] for r in db.execute(text(f"""
            SELECT error FROM source_crawl_runs
            WHERE source_id = :sid
              AND started_at > now() - interval '{int(days)} days'
              AND status = 'failed'
        """), {"sid": str(sid)})]
        if not errs:
            continue                                  # nothing recent to judge on — leave it
        entry = {"id": str(sid), "name": name, "url": url, "status": status,
                 "cf": cf or 0, "feeds": feeds, "runs": len(errs)}
        if all(_is_internal(e) for e in errs):
            healable.append(entry)
        else:
            remote = next((e for e in errs if not _is_internal(e)), "")
            entry["reason"] = (remote or "")[:70]
            blocked.append(entry)
    return healable, blocked


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--days", type=int, default=30, help="window of runs to judge on (default 30)")
    ap.add_argument("--apply", action="store_true", help="write. Omit for a dry run (default).")
    args = ap.parse_args()

    with SessionLocal() as db:
        healable, blocked = find_candidates(db, args.days)

        print(f"\nheal_internal_failures — {args.days}-day window"
              f"   [{'APPLY' if args.apply else 'DRY RUN — nothing written'}]\n")

        if not healable:
            print("  No source failed for internal reasons ONLY. Nothing to heal.\n")
        else:
            print(f"  HEALABLE — every failed run was ours ({len(healable)}):")
            for c in healable:
                print(f"    [{(c['feeds'] or '-')[:14]:<14}] {(c['name'] or '')[:34]:<36} "
                      f"{c['status']:<9} cf={c['cf']:<4} ({c['runs']} failed runs)")
                print(f"                     {c['url'][:74]}")
            print()

        if blocked:
            print(f"  LEFT ALONE — at least one genuine remote failure ({len(blocked)}):")
            for c in blocked[:10]:
                print(f"    {(c['name'] or '')[:34]:<36} {c['reason']}")
            if len(blocked) > 10:
                print(f"    ... and {len(blocked) - 10} more")
            print()

        if args.apply and healable:
            for c in healable:
                # Reuse the runtime's own health vocabulary rather than restating it.
                db.execute(text("""
                    UPDATE sources
                       SET consecutive_failures = 0,
                           status = CASE WHEN status IN ('failed','degraded')
                                         THEN 'active' ELSE status END
                     WHERE id = :i
                """), {"i": c["id"]})
            db.commit()
            print(f"  {len(healable)} source(s) returned to the active rotation.")
            print("  They rejoin the normal dispatch cadence instead of a multi-day backoff.\n")
        elif not args.apply and healable:
            print("  Re-run with --apply to write.\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())

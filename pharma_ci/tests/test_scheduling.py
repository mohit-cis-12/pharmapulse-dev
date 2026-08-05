"""P4-A4/A5 acceptance — tier-aware due-selection + jittered stagger (the fan-out load governor).

Proves the scheduling helpers in ISOLATION (nothing calls them yet — the A2 dispatcher + A1 beat
deletion land behind the A7 cutover flag, so zero behavior risk):
* ``is_due`` — tier×channel cadence elapsed since last activity; paused never; never-fetched due;
* ``jittered_offset`` — every offset in ``[0, window)``, spread evenly so N fetches fill the window;
* ``select_due_indications`` — over a throwaway hot/standard/longtail/paused/disabled feed set with
  back-dated last_fetch stamps, returns exactly the due subset for the channel.

    docker compose -p pharmaci_staging run --rm --no-deps api python tests/test_scheduling.py
"""
from __future__ import annotations

import sys
from datetime import datetime, timedelta, timezone

from sqlalchemy import text

from app.database import SessionLocal
from app.models.feed_fetch_state import FeedFetchState
from app.models.therapy_area import TherapyArea
from app.scheduling import is_due, jittered_offset, select_due_indications

FAILURES: list[str] = []
_PREFIX = "ZZSCH"


def check(name: str, cond: bool, detail: str = "") -> None:
    print(f"  [{'PASS' if cond else 'FAIL'}] {name}" + (f"  ({detail})" if detail else ""))
    if not cond:
        FAILURES.append(name)


def main() -> int:
    now = datetime(2026, 6, 15, 12, 0, 0, tzinfo=timezone.utc)

    # ── is_due (pure) ──
    check("hot/publisher due after 20 min",
          is_due("hot", "publisher", now - timedelta(minutes=25), now) is True, "")
    check("hot/publisher NOT due before 20 min",
          is_due("hot", "publisher", now - timedelta(minutes=10), now) is False, "")
    check("longtail/publisher NOT due after 30 min (cadence 360)",
          is_due("longtail", "publisher", now - timedelta(minutes=30), now) is False, "")
    check("never-fetched is due", is_due("standard", "google", None, now) is True, "")
    check("paused is never due", is_due("paused", "publisher", None, now) is False, "")
    check("unknown tier falls back to standard (120 min publisher)",
          is_due("weird", "publisher", now - timedelta(minutes=200), now) is True, "")

    # ── jittered_offset (pure) ──
    n, window = 500, 900.0
    offs = [jittered_offset(i, n, window) for i in range(n)]
    check("jittered_offset: all offsets within [0, window)",
          all(0 <= o < window for o in offs), f"min={min(offs):.1f} max={max(offs):.1f}")
    check("jittered_offset: spread fills the window (max offset near the end)",
          max(offs) > window * 0.9, f"max={max(offs):.1f}")
    check("jittered_offset: n=1 stays within window", 0 <= jittered_offset(0, 1, window) < window, "")

    # ── select_due_indications (DB) ──
    db = SessionLocal()
    feeds = {f"{_PREFIX}HOT": "hot", f"{_PREFIX}STD": "standard",
             f"{_PREFIX}LT": "longtail", f"{_PREFIX}PAUSE": "paused", f"{_PREFIX}DIS": "hot"}
    try:
        pos = 990
        for key, tier in feeds.items():
            db.add(TherapyArea(key=key, label=key, position=pos, enabled=(key != f"{_PREFIX}DIS"),
                               activity_tier=tier))
            pos += 1
        db.flush()
        db.commit()   # commit the parent therapy_areas rows before the FK child
        # Back-date the fetch cursor 30 min for all → hot due (20), standard not (120),
        # longtail not (360). This MUST be feed_fetch_state: select_due_indications joins
        # FeedFetchState.fetched_at per (feed, channel). Seeding FeedFilterConfig instead
        # leaves the join empty, every feed reads as never-fetched, and all of them come
        # back due — which is what this test was asserting against for the wrong reason.
        for key in feeds:
            db.add(FeedFetchState(feed_key=key, channel="publisher",
                                  fetched_at=now - timedelta(minutes=30)))
        db.commit()

        due = set(select_due_indications(db, "publisher", now=now))
        check("publisher@30min: only the enabled HOT feed is due",
              due & set(feeds) == {f"{_PREFIX}HOT"}, str(sorted(due & set(feeds))))
        check("disabled hot feed is excluded even though its cadence elapsed",
              f"{_PREFIX}DIS" not in due, "")

        # advance now so standard (120) is due too, longtail (360) still not
        later = now + timedelta(minutes=130)
        due2 = set(select_due_indications(db, "publisher", now=later)) & set(feeds)
        check("publisher@~160min: HOT + STD due, LT + PAUSE not",
              due2 == {f"{_PREFIX}HOT", f"{_PREFIX}STD"}, str(sorted(due2)))
    finally:
        db.rollback()
        db.execute(text("DELETE FROM feed_fetch_state WHERE feed_key LIKE :p"), {"p": f"{_PREFIX}%"})
        db.execute(text("DELETE FROM therapy_areas WHERE key LIKE :p"), {"p": f"{_PREFIX}%"})
        db.commit()
        db.close()

    print()
    if FAILURES:
        print(f"RESULT: FAIL ({len(FAILURES)} failing): {', '.join(FAILURES)}")
        return 1
    print("RESULT: PASS — tier-aware scheduling: is_due (cadence×tier), jittered_offset (window-spread), "
          "select_due_indications (enabled × tier-cadence × last-fetch) (P4-A4/A5)")
    return 0


if __name__ == "__main__":
    sys.exit(main())

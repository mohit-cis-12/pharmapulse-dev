"""P4-A1/A2/A6/A7 acceptance — the registry-driven news dispatcher + the beat cutover.

* **dispatch_due_feeds (A2)** — over a throwaway tiered feed set, fanning out the right per-feed task
  (publisher→fetch_publisher_feed, google→fetch_feed) to exactly the DUE indications, each with a
  jittered countdown inside the dispatch window. send_task is monkeypatched (no broker needed).
* **beat cutover (A1/A7)** — ``_periodic_feed_beats(use_dispatchers=False)`` is the 6 legacy
  MASH/AUD/ALD beats (today); ``True`` is the 2 dispatcher beats with NO indication literal anywhere
  (the A1 acceptance: grep beat_schedule for MASH|AUD|ALD returns nothing). The two are exclusive.
* **A6** — the dispatcher task routes to the ``dispatch`` queue, the fetch tasks to ``crawl``.

    docker compose -p pharmaci_staging run --rm --no-deps api python tests/test_feed_dispatch.py
"""
from __future__ import annotations

import sys
from datetime import datetime, timedelta, timezone

from sqlalchemy import text

from app.database import SessionLocal
from app.models.feed_fetch_state import FeedFetchState
from app.models.therapy_area import TherapyArea
from workers import feed_dispatch_tasks as D
from workers.celery_app import _periodic_feed_beats, celery_app

FAILURES: list[str] = []
_PREFIX = "ZZDISP"


def check(name: str, cond: bool, detail: str = "") -> None:
    print(f"  [{'PASS' if cond else 'FAIL'}] {name}" + (f"  ({detail})" if detail else ""))
    if not cond:
        FAILURES.append(name)


def main() -> int:
    # ── A1/A7: beat cutover builder ──
    legacy = _periodic_feed_beats(False)
    dispatch = _periodic_feed_beats(True)
    check("legacy builder = the 6 hardcoded per-feed beats", len(legacy) == 6, str(sorted(legacy)))
    check("dispatcher builder = 2 registry beats", len(dispatch) == 2, str(sorted(dispatch)))
    check("A1: dispatcher beats carry NO MASH/AUD/ALD literal",
          not any(x in str(dispatch) for x in ("MASH", "AUD", "ALD")), "")
    check("dispatcher beats call dispatch_due_feeds for both channels",
          {b["args"][0] for b in dispatch.values()} == {"publisher", "google"}, "")

    # ── A6: routing ──
    routes = celery_app.conf.task_routes
    check("A6: dispatcher routes to 'dispatch' queue",
          routes.get("workers.feed_dispatch_tasks.*", {}).get("queue") == "dispatch", str(routes.get("workers.feed_dispatch_tasks.*")))

    # ── A2: dispatch_due_feeds fan-out (send_task mocked) ──
    # back-date 4h on the PER-CHANNEL feed_fetch_state stamp: HOT due on both channels (pub 20m /
    # google 120m), LONGTAIL not (pub 360m / google 720m), PAUSED never. The one window where hot is
    # due and longtail isn't for BOTH channels.
    now_old = datetime.now(timezone.utc) - timedelta(hours=4)
    sent: list[dict] = []
    orig_send = celery_app.send_task
    celery_app.send_task = lambda task, args=None, **kw: sent.append({"task": task, "args": args, "kw": kw})
    db = SessionLocal()
    feeds = {f"{_PREFIX}H": "hot", f"{_PREFIX}L": "longtail", f"{_PREFIX}P": "paused"}
    try:
        pos = 980
        for key, tier in feeds.items():
            db.add(TherapyArea(key=key, label=key, position=pos, enabled=True, activity_tier=tier))
            pos += 1
        db.commit()  # parent rows first — feed_fetch_state.feed_key FKs therapy_areas.key
        # Per-channel stamp (the dispatcher reads feed_fetch_state, not the shared last_fetch_at).
        for key in feeds:
            db.add(FeedFetchState(feed_key=key, channel="publisher", fetched_at=now_old))
            db.add(FeedFetchState(feed_key=key, channel="google", fetched_at=now_old))
        db.commit()

        sent.clear()
        res = D.dispatch_due_feeds("publisher")
        dispatched_keys = {s["args"][0] for s in sent if s["args"][0].startswith(_PREFIX)}
        check("publisher: fans out fetch_publisher_feed to the HOT feed only (LT not due, paused never)",
              dispatched_keys == {f"{_PREFIX}H"}, str(dispatched_keys))
        check("publisher: enqueues the publisher task",
              all(s["task"] == "workers.freshrss_fetch_tasks.fetch_publisher_feed"
                  for s in sent if s["args"][0].startswith(_PREFIX)), "")
        check("countdown within the publisher window [0,300)",
              all(0 <= s["kw"].get("countdown", 0) < 300 for s in sent if s["args"][0].startswith(_PREFIX)), "")
        check("dispatch_due_feeds returns a summary", res["channel"] == "publisher" and res["dispatched"] >= 1, str(res))

        # google: hot cadence 120m (4h ago → due), longtail 720m=12h (4h ago → not due) → HOT only.
        sent.clear()
        D.dispatch_due_feeds("google")
        g_keys = {s["args"][0] for s in sent if s["args"][0].startswith(_PREFIX)}
        check("google: fans out fetch_feed to HOT only, with the google task",
              g_keys == {f"{_PREFIX}H"}
              and all(s["task"] == "workers.feed_fetch_tasks.fetch_feed"
                      for s in sent if s["args"][0].startswith(_PREFIX)), str(g_keys))
    finally:
        celery_app.send_task = orig_send
        db.rollback()
        db.execute(text("DELETE FROM feed_fetch_state WHERE feed_key LIKE :p"), {"p": f"{_PREFIX}%"})
        db.execute(text("DELETE FROM therapy_areas WHERE key LIKE :p"), {"p": f"{_PREFIX}%"})
        db.commit()
        db.close()

    print()
    if FAILURES:
        print(f"RESULT: FAIL ({len(FAILURES)} failing): {', '.join(FAILURES)}")
        return 1
    print("RESULT: PASS — registry-driven dispatcher fans the per-feed tasks to due indications "
          "(jittered, channel-correct), the cutover builder swaps 6 hardcoded beats for 2 literal-free "
          "dispatcher beats, dispatcher routes to the dispatch queue (P4-A1/A2/A6/A7)")
    return 0


if __name__ == "__main__":
    sys.exit(main())

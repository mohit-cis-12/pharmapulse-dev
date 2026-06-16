"""Tier-aware news dispatcher (P4-A2) — replaces the 6 hardcoded per-indication beats.

On each cheap dispatch tick (Beat: publisher every 5 min, google every 15 min — gated behind
``settings.use_feed_dispatchers``, P4-A7), this asks the registry which indications are DUE for the
channel (``app.scheduling.select_due_indications``, tier × cadence × last-fetch) and fans the EXISTING
per-feed tasks (``fetch_publisher_feed`` / ``fetch_feed``) out across the dispatch window with a
jittered stagger (``app.scheduling.jittered_offset``) so 50 or 3,000 due fetches never burst on one
second. Beat work becomes O(1) in indications; the fan-out scale lives in workers.

The dispatcher itself runs on the cheap ``dispatch`` queue (P4-A6); the fetch tasks it enqueues route
to ``crawl`` via the existing ``task_routes``, exactly as Beat dispatched them before — so downstream
behavior (incl. the INGEST_NM_ENABLED self-gating of the per-feed tasks) is unchanged. #3,001 is just
another row ``select_due_indications`` may return — no beat, no deploy.
"""
from __future__ import annotations

from app.database import SessionLocal
from app.scheduling import jittered_offset, record_scheduler_run, select_due_indications
from workers.celery_app import celery_app

# Which per-feed task each channel fans out to (the tasks are unchanged; they're now CALLED by the
# dispatcher rather than by Beat).
_CHANNEL_TASK = {
    "publisher": "workers.freshrss_fetch_tasks.fetch_publisher_feed",
    "google": "workers.feed_fetch_tasks.fetch_feed",
}
# The dispatch window per channel (seconds) = the dispatcher's own Beat interval. The fan-out is
# spread across it so the burst fills the window evenly.
_DISPATCH_WINDOW_S = {"publisher": 300.0, "google": 900.0}


@celery_app.task(name="workers.feed_dispatch_tasks.dispatch_due_feeds")
def dispatch_due_feeds(channel: str) -> dict:
    """Fan out the channel's per-feed fetch task to every DUE indication, jitter-staggered.
    ``channel`` is ``"publisher"`` | ``"google"``. Returns a summary dict (lands in the result backend
    + A8's scheduler_runs later)."""
    task = _CHANNEL_TASK[channel]
    window = _DISPATCH_WINDOW_S[channel]
    with SessionLocal() as db:
        due = select_due_indications(db, channel)
        try:
            record_scheduler_run(db, channel, due)  # A8 observability; best-effort
        except Exception:  # noqa: BLE001
            db.rollback()
    n = len(due)
    for i, key in enumerate(due):
        # Route to crawl via the existing task_routes (no explicit queue) — identical to how Beat
        # enqueued the per-feed task before the cutover.
        celery_app.send_task(task, args=(key,), countdown=jittered_offset(i, n, window))
    return {"channel": channel, "dispatched": n, "keys": due}

"""Celery application — distributed task queue for crawl / filter / enrich work.

Three logical queues with very different throughput profiles:

* ``crawl``  — I/O-bound scraping. Launch its workers with ``--concurrency=16``.
* ``filter`` — fast keyword / NER passes. Launch with ``--concurrency=32``.
* ``enrich`` — LLM calls, bounded by API quotas. Launch with ``--concurrency=4``.

Concurrency in Celery is a *per-worker-process* setting, so it is supplied at
launch time (see docker-compose.yml) rather than here. This module owns the
queue topology, routing, retry policy and the Beat schedule.
"""
from __future__ import annotations

from app import feature_flags

from celery import Celery
from celery.schedules import crontab
from celery.signals import worker_process_init
from kombu import Queue

from app.config import settings

# Crash-safety: never write core dumps. Under concurrency the stealth Chromium
# can segfault; an unbounded RLIMIT_CORE lets the kernel write multi-GB cores
# that fill the disk and take down the co-located Postgres/Redis/MinIO (the
# 80GB disk-fill failure mode). Belt to the docker-compose `ulimits: core: 0`.
try:
    import resource as _resource

    _resource.setrlimit(_resource.RLIMIT_CORE, (0, 0))
except Exception:  # noqa: BLE001 — non-POSIX / restricted env; compose ulimit still applies
    pass

celery_app = Celery(
    "pharma_ci",
    broker=settings.celery_broker_url,
    backend=settings.celery_result_backend,
    include=[
        "workers.crawl_tasks",
        "workers.feed_dispatch_tasks",
        "workers.onboarding_tasks",
        "workers.feed_fetch_tasks",
        "workers.freshrss_fetch_tasks",
        "workers.alert_tasks",
        "workers.enrich_tasks",
        "workers.workflow_tasks",
        "workers.health_tasks",
        "workers.source_repair_tasks",
        "workers.intelligence_tasks",
        "workers.monitor_tasks",
        "workers.alert_rule_tasks",
        "workers.regulatory_tasks",
        "workers.registry_tasks",
        "workers.live_tasks",
    ],
)


@worker_process_init.connect
def _reset_db_pool_on_fork(**_kwargs) -> None:
    """Give every prefork pool child its OWN SQLAlchemy connection pool.

    The engine + pool are created once in the parent at import time. Celery's
    prefork pool then ``fork()``s children that inherit the parent's pooled
    psycopg2 connections (the live TCP sockets). psycopg2 connections are NOT
    fork-safe: if two children transmit on the same inherited socket, the
    libpq protocol stream corrupts and queries fail with
    ``DatabaseError('... PGRES_TUPLES_OK and no message from the libpq')`` —
    the intermittent 2026-06-24 fetch_publisher_feed failures. Disposing the
    pool in each child forces it to open fresh, private connections lazily.
    """
    from app.database import engine

    engine.dispose()


# Recommended per-queue worker concurrency (applied via the worker CLI).
# ``crawl_low`` runs at concurrency=2 so medium-priority full-text fetches
# drip out slowly — that's the rate cap protecting us from publisher blocks.
# ``live_interim`` = the live-pane transcriber loops; runs on a THREADS pool
# (one process, one shared model), so its concurrency = max concurrent live
# sessions tracked. ``live_final`` = post-call heavy jobs on a prefork lane so a
# long local final never blocks a live pane. ``live`` kept for back-compat drain.
QUEUE_CONCURRENCY = {"crawl": 16, "extract": 8, "crawl_low": 2, "filter": 32, "enrich": 4, "dispatch": 2,
                     "ctgov": 8, "live": 1, "live_interim": 8, "live_final": 1}

celery_app.conf.update(
    # Serialization
    task_serializer="json",
    result_serializer="json",
    accept_content=["json"],
    timezone="UTC",
    enable_utc=True,
    # Results expire after 24h.
    result_expires=60 * 60 * 24,
    # Reliability: only ack after the task finishes; survive worker loss.
    task_acks_late=True,
    task_reject_on_worker_lost=True,
    worker_prefetch_multiplier=1,
    # Recycle each pool child after N tasks so a slowly-leaked Chromium / RSS
    # creep (orphaned browser subprocesses, fragmented memory) is reclaimed
    # periodically instead of accumulating until the worker can't fork / OOMs.
    worker_max_tasks_per_child=75,
    # Retry defaults — 3 attempts with exponential backoff.
    task_default_retry_delay=30,
    # GLOBAL time-limit ceiling — backstop against the 2026-06-17 deadlock: a task
    # with no time limit that hangs on a network call (LLM / scrape) holds its pool
    # slot FOREVER; once all slots hang, the worker is frozen. This generous ceiling
    # lets legitimately-long batch/feed jobs (sync_landscape, fetch_feed's paced
    # query sweep) survive, while the per-item I/O tasks below get TIGHT per-task
    # limits so a single hang frees its slot in ~2 min.
    #
    # CRITICAL: the ceiling MUST live here as the app-level default, NOT in
    # task_annotations["*"]. Celery's resolve_all() applies the specific-task
    # annotation FIRST and the "*" wildcard LAST, so a "*" annotation OVERWRITES
    # every per-task limit — which silently pinned ALL per-item tasks at 3300/3600
    # (the 2026-06-24 enrichment-stranding bug). App-level task_*_time_limit is the
    # lowest-precedence default, which per-task annotations correctly override.
    task_soft_time_limit=3300,  # 55 min — raises SoftTimeLimitExceeded (catchable)
    task_time_limit=3600,       # 60 min — hard SIGKILL of the pool child
    task_annotations={
        "*": {
            "max_retries": 3,
            "retry_backoff": True,
            "retry_backoff_max": 600,
            "retry_jitter": True,
        },
        # Per-item I/O tasks — a hung fetch / scrape / LLM call must NOT pin a
        # slot. These run thousands of times, so they are where the pool dies.
        # These override the app-level ceiling above (annotations beat defaults).
        "workers.crawl_tasks.fetch_full_text": {"soft_time_limit": 90, "time_limit": 120},
        "workers.crawl_tasks.crawl_source": {"soft_time_limit": 150, "time_limit": 180},
        "workers.enrich_tasks.enrich_article": {"soft_time_limit": 120, "time_limit": 150},
        "workers.enrich_tasks.generate_embedding": {"soft_time_limit": 60, "time_limit": 90},
        # CI Scientists Live — the transcription loop + post-call pipeline are
        # legitimately long (a full call can run ~2h). Generous per-task limits
        # override the app-level ceiling above (04 §5).
        "workers.live_tasks.session_transcriber": {"soft_time_limit": 7200, "time_limit": 7500},
        "workers.live_tasks.process_event": {"soft_time_limit": 7200, "time_limit": 7500},
        # A feed's Google sweep is SERIAL and deliberately paced (human_pause plus a
        # 30-60 s macro cooldown every 12 requests), so its runtime scales with the
        # number of keyword rules, not with any one request. A large pack overruns the
        # app-level 55-minute default part-way through and the tail of the sweep is
        # simply never fetched — silently, since a SoftTimeLimitExceeded on a partly
        # finished sweep looks the same as a completed one. Size this to the largest
        # pack, not the smallest: KRAS ships ~360 rules (~1 h at the pacing floor).
        "workers.feed_fetch_tasks.fetch_feed": {"soft_time_limit": 7200, "time_limit": 7500},
    },
    # Queue topology. ``crawl_low`` is the rate-capped overflow queue used
    # for medium-priority fetch_full_text dispatches — concurrency=2 caps the
    # request rate against publishers.
    task_default_queue="filter",
    task_queues=(
        Queue("crawl"),
        # Article text extraction — deliberately separate from `crawl` so it is never
        # queued behind a source-polling burst (see task_routes below).
        Queue("extract"),
        Queue("crawl_low"),
        Queue("filter"),
        Queue("enrich"),
        Queue("dispatch"),
        Queue("ctgov"),
        Queue("live"),
        Queue("live_interim"),
        Queue("live_final"),
    ),
    # Route each task family to its dedicated queue. ``dispatch`` (P4-A6) is a cheap, low-concurrency
    # lane so the registry-driven dispatcher always ticks even when ``crawl`` is saturated.
    task_routes={
        # fetch_full_text gets its OWN queue. This exact key beats the
        # `workers.crawl_tasks.*` glob below regardless of dict order — Celery's
        # MapRoute splits literal keys from glob patterns and tries every literal
        # first — but keep it written above the glob so it reads the way it resolves.
        #
        # A queue is a FIFO. With everything in `crawl`, one dispatch tick of ~380
        # crawl_source tasks sits AHEAD of every fetch_full_text behind it — and an
        # article cannot be enriched until its text is extracted, so the whole feed
        # stalls behind source polling. Measured 2026-08-07 on production: crawl depth
        # 13,170 with only 13 fetch_full_text completions in 15 minutes, while 170
        # articles sat in `processing` waiting on exactly that extraction.
        #
        # Separating them lets the worker round-robin between queues, so extraction
        # progresses regardless of how deep the polling backlog is. It does NOT need a
        # second worker to help — the starvation is FIFO ordering, not slot count.
        #
        # Only the HIGH-priority `.delay()` dispatches move here. The medium-priority
        # sites pass `queue="crawl_low"` to apply_async explicitly, which outranks this
        # route, so their publisher rate cap (concurrency=2) is untouched.
        "workers.crawl_tasks.fetch_full_text": {"queue": "extract"},
        "workers.crawl_tasks.*": {"queue": "crawl"},
        "workers.feed_dispatch_tasks.*": {"queue": "dispatch"},
        "workers.feed_fetch_tasks.*": {"queue": "crawl"},
        "workers.freshrss_fetch_tasks.*": {"queue": "crawl"},
        "workers.enrich_tasks.*": {"queue": "enrich"},
        # The post-landing alert pass. decide_alert is per-article LLM work, so it belongs on
        # `enrich`; its sweep must NOT sit on the lane it feeds, or it cannot run at exactly
        # the moment it is needed most — when that lane is backed up. Both queues are already
        # served by celery_worker; a task routed to a queue no worker consumes never errors,
        # it simply never runs.
        "workers.alert_tasks.decide_alert": {"queue": "enrich"},
        "workers.alert_tasks.sweep_alert_candidates": {"queue": "dispatch"},
        # P4-B2: the per-indication CT.gov sync fan-out runs on a dedicated low-concurrency lane so a
        # 3,000-wide chord is polite to CT.gov and never exhausts the DB pool / crawl fleet.
        "workers.intelligence_tasks.sync_one_indication": {"queue": "ctgov"},
        # Per-capture CT.gov change scrape for a just-enriched trial-update article —
        # same polite CT.gov lane so it never competes with the crawl/enrich fleet.
        "workers.intelligence_tasks.compute_trial_change_for_article": {"queue": "ctgov"},
        # P5-C5: the onboarding backfill is a single bounded CT.gov sync — same polite lane.
        "workers.onboarding_tasks.*": {"queue": "ctgov"},
        # CI Scientists Live — SPLIT lanes so interim panes and post-call finals
        # never block each other (04 §5 scale rework). Interim on the threads-pool
        # live_worker_interim (one shared model, N concurrent sessions); finals +
        # the hygiene sweep on the prefork live_worker_final.
        "workers.live_tasks.session_transcriber": {"queue": "live_interim"},
        "workers.live_tasks.process_event": {"queue": "live_final"},
        "workers.live_tasks.live_calendar_sweep": {"queue": "live_final"},
        "workers.live_tasks.live_media_janitor": {"queue": "live_final"},
    },
)

# Beat schedule — periodic orchestration tasks.
#
# PRIMARY discovery: publisher RSS via FreshRSS, every 20 minutes. FreshRSS
# polls publishers on its own internal cron — we just consume what it has.
# Staggered minute offsets so the three feeds never fire concurrently.
#
# SUPPLEMENTARY discovery: Google News RSS, every 2 hours. Off-the-clock
# minute offsets + the 0-60 s initial jitter inside fetch_feed mean the
# actual HTTP burst lands at a different second on every cycle. The 30-day
# Redis decoder cache keeps repeat URL resolutions off Google entirely.
def _periodic_feed_beats(use_dispatchers: bool) -> dict:
    """P4-A1/A7 — the per-indication news beats. With ``use_dispatchers`` OFF (default) this is the 6
    legacy hardcoded MASH/AUD/ALD beats (today's behavior EXACTLY). With it ON, those 6 are replaced
    by two registry-driven dispatcher beats (P4-A2) — Beat work is then O(1) in indications and adding
    #3,001 needs no beat. The two paths are mutually exclusive so a feed is never double-fetched."""
    if use_dispatchers:
        return {
            "publisher-dispatch-every-5-min": {
                "task": "workers.feed_dispatch_tasks.dispatch_due_feeds",
                "schedule": crontab(minute="*/5"),
                "args": ("publisher",),
            },
            "google-dispatch-every-15-min": {
                "task": "workers.feed_dispatch_tasks.dispatch_due_feeds",
                "schedule": crontab(minute="*/15"),
                "args": ("google",),
            },
        }
    return {
        "publisher-mash-every-20-min": {
            "task": "workers.freshrss_fetch_tasks.fetch_publisher_feed",
            "schedule": crontab(minute="5,25,45"),
            "args": ("MASH",),
        },
        "publisher-aud-every-20-min": {
            "task": "workers.freshrss_fetch_tasks.fetch_publisher_feed",
            "schedule": crontab(minute="10,30,50"),
            "args": ("AUD",),
        },
        "publisher-ald-every-20-min": {
            "task": "workers.freshrss_fetch_tasks.fetch_publisher_feed",
            "schedule": crontab(minute="15,35,55"),
            "args": ("ALD",),
        },
        "google-mash-every-2h": {
            "task": "workers.feed_fetch_tasks.fetch_feed",
            "schedule": crontab(minute="17", hour="*/2"),
            "args": ("MASH",),
        },
        "google-aud-every-2h": {
            "task": "workers.feed_fetch_tasks.fetch_feed",
            "schedule": crontab(minute="27", hour="0,2,4,6,8,10,12,14,16,18,20,22"),
            "args": ("AUD",),
        },
        "google-ald-every-2h": {
            "task": "workers.feed_fetch_tasks.fetch_feed",
            "schedule": crontab(minute="37", hour="1,3,5,7,9,11,13,15,17,19,21,23"),
            "args": ("ALD",),
        },
    }


celery_app.conf.beat_schedule = {
    # P2-B1 fetch convergence — ONE global-stream pull matching all enabled feeds.
    # Always scheduled, but SELF-GATES at runtime: no-op unless INGEST_NM_ENABLED is on
    # (and then the 3 per-feed tasks above self-gate OFF). Fires every ~20 min staggered
    # off the per-feed slots, so flag-on freshness ≥ the busiest per-feed cadence.
    "fetch-all-feeds-converged": {
        "task": "workers.freshrss_fetch_tasks.fetch_all_feeds",
        "schedule": crontab(minute="7,27,47"),
    },
    # The ~1000-URL monitor: every 30 min, crawl each active company news/PR
    # listing page (scrapy/playwright sources) via the multi-step stealth
    # listing crawl. Offset from the RSS feeds above so the bursts don't overlap.
    "listing-sources-every-30-min": {
        "task": "workers.crawl_tasks.dispatch_listing_sources",
        "schedule": crontab(minute="0,30"),
    },
    # Direct RSS feeds (FiercePharma, Endpoints, FDA, …) every 30 min, offset
    # from the listing burst. dispatch_crawl_batch is not scheduled, so this is
    # the only thing that polls active rss Source rows.
    "rss-sources-every-30-min": {
        "task": "workers.crawl_tasks.dispatch_rss_sources",
        "schedule": crontab(minute="13,43"),
    },
    # Self-healing: hourly at :50, re-probe degraded/failed sources on a per-
    # source backoff so a source that recovers (URL fixed, site back up) flips
    # itself back to active instead of staying frozen out of the rotation.
    "recovery-probes-hourly": {
        "task": "workers.crawl_tasks.dispatch_recovery_probes",
        "schedule": crontab(minute=50),
    },
    # User-configurable automation: check every 15 min for due workflows
    # (scheduled digests). Replaces the old single hardcoded 07:00 digest —
    # that behaviour is preserved by a seeded "Daily CI Digest" workflow.
    "workflows-tick-every-15-min": {
        "task": "workers.workflow_tasks.tick_workflows",
        "schedule": crontab(minute="*/15"),
    },
    # Source-health monitor: hourly at :20 (offset from the crawl bursts).
    # Alerts on transitions (new breakages + recoveries), so no hourly spam.
    "source-health-hourly": {
        "task": "workers.health_tasks.check_source_health",
        "schedule": crontab(minute=20),
    },
    # Weekly source auto-repair: Monday 03:45 UTC (off-peak, clear of the hourly
    # health check and crawl bursts). Weekly because a company's public URL
    # doesn't change often enough to justify daily Brave Search API spend, and
    # re-searching a still-broken source more often just burns budget on the
    # same answer (see app/source_repair.py: source_repair_retry_days throttles
    # per-source regardless of this cadence).
    "repair-unhealthy-sources-weekly": {
        "task": "workers.source_repair_tasks.repair_unhealthy_sources",
        "schedule": crontab(minute=45, hour=3, day_of_week=1),
    },
    # Self-heal stranded ingestion: every 15 min (offset), re-dispatch enrich for
    # any article stuck in `processing` past the few-second happy path — a worker
    # restart drops in-flight enrich tasks and nothing else retries them, so they
    # would otherwise stay invisible forever (the 2026-06-24 stranding).
    "reenqueue-stranded-articles-every-15-min": {
        "task": "workers.enrich_tasks.reenqueue_stranded_articles",
        "schedule": crontab(minute="8,23,38,53"),
    },
    # ── Tier-2 intelligence layer ────────────────────────────────────────────
    # Landscape: refresh the CT.gov pipeline model + readout catalysts daily at
    # 04:40 UTC (quiet window). Catalysts: LLM-extract corpus catalysts daily at
    # 05:10. Signals: detect change every 6 hours at :50.
    "landscape-sync-daily": {
        "task": "workers.intelligence_tasks.sync_landscape",
        "schedule": crontab(minute=40, hour=4),
    },
    "catalysts-refresh-daily": {
        "task": "workers.intelligence_tasks.refresh_catalysts",
        "schedule": crontab(minute=10, hour=5),
    },
    "signals-detect-6h": {
        "task": "workers.intelligence_tasks.detect_signals",
        "schedule": crontab(minute=50, hour="*/6"),
    },
    # Trial Change Intelligence: pull CT.gov record history for tracked trials
    # and persist graded field-level changes. Daily at 05:40, after the
    # landscape sync has refreshed the tracked-trial set.
    "trial-changes-daily": {
        "task": "workers.intelligence_tasks.detect_trial_changes",
        "schedule": crontab(minute=40, hour=5),
    },
    # P4-B8 landscape-sync catch-up: hourly at :05, enqueue any indication whose sync fell > 2× its
    # tier cadence behind (self-heal). Self-gates to a no-op unless use_sync_chord is on.
    "sync-backfill-hourly": {
        "task": "workers.intelligence_tasks.dispatch_sync_backfill",
        "schedule": crontab(minute=5),
    },
    # Position watch (T3): ahead-of-time alerting — daily at 06:10, after the
    # landscape/catalyst sync, emit threat signals for upcoming competitor
    # catalysts that could shift a tracked My-Asset position. Surfaces in the bell.
    "position-watch-daily": {
        "task": "workers.intelligence_tasks.position_watch",
        "schedule": crontab(minute=10, hour=6),
    },
    # User-defined monitors (slice 3.1): hourly sweep at :15 (offset from the
    # crawl/signal bursts) — re-runs every active monitor whose cadence is due
    # (hourly: each sweep; 6h/daily: by last_run_at age) and diffs results.
    "monitors-evaluate-hourly": {
        "task": "workers.monitor_tasks.evaluate_due_monitors",
        "schedule": crontab(minute=15),
    },
    # Alert rule engine (slice 3.2): hourly sweep at :25 (after the monitor
    # sweep at :15 so fresh monitor events are seen the same hour) — immediate
    # rules fire pending-review alerts, digest rules accumulate. The daily
    # digest flush at 07:00 UTC rolls each rule's items into one alert (after
    # the 04:40-06:10 intelligence syncs, so overnight changes make the cut).
    # The post-landing alert pass (the "second AI run"): find articles that have LANDED in a
    # feed and not yet been evaluated, and ask the model which of that feed's ticked criteria
    # they satisfy. Every 15 min — the evaluation ledger makes re-scanning the same window
    # free, so cadence trades alert latency against LLM spend, never correctness.
    "alert-criteria-sweep": {
        "task": "workers.alert_tasks.sweep_alert_candidates",
        "schedule": crontab(minute="*/15"),
    },
    "alert-rules-sweep-hourly": {
        "task": "workers.alert_rule_tasks.sweep_alert_rules",
        "schedule": crontab(minute=25),
    },
    "alert-digests-flush-daily": {
        "task": "workers.alert_rule_tasks.flush_alert_digests",
        "schedule": crontab(minute=0, hour=7),
    },
    # Authoritative regulatory catalysts (slice 4.2 — P076-S006): scrape the
    # FDA AdComm calendar weekly, Mondays 05:55 UTC — after the 05:10 corpus
    # catalyst refresh so freshly-guessed dates get superseded the same morning.
    # The FDA calendar changes slowly; weekly is plenty, and the task degrades
    # to {'ok': False} on any fetch/parse failure rather than crashing the beat.
    "fda-adcomm-sync-weekly": {
        "task": "workers.regulatory_tasks.sync_fda_adcomm",
        "schedule": crontab(minute=55, hour=5, day_of_week=1),
    },
    # Forecast-ledger outcome resolution (P051-S001): weekly, Mondays 06:40 UTC
    # (quiet window) — after that morning's landscape sync (04:40) and trial-
    # change pull (05:40) so predictions are graded against the freshest
    # statuses. Weekly is plenty: phase advances/terminations move slowly.
    "forecast-resolve-weekly": {
        "task": "workers.intelligence_tasks.resolve_forecast_outcomes",
        "schedule": crontab(minute=40, hour=6, day_of_week=1),
    },
    # Multi-registry coverage (slice 4.1 — P075-S001): pull EU CTIS + WHO ICTRP
    # for every enabled therapy area weekly, Tuesdays 05:50 UTC — after Monday's
    # AdComm/forecast jobs and the daily 04:40 landscape sync, so the CT.gov NCT
    # set the cross-ref linker matches against is fresh. Registries move slowly;
    # weekly is plenty, and each adapter degrades to [] rather than crashing.
    "registries-sync-weekly": {
        "task": "workers.registry_tasks.sync_registries",
        "schedule": crontab(minute=50, hour=5, day_of_week=2),
    },
    # CI Scientists Live — hourly hygiene at :48 (offset from the crawl/health
    # bursts): resurrect orphaned live transcriber loops (lock expired) + flag
    # chunk-starved capture sessions 'stalled'. Cheap; degrades to a no-op.
    "live-calendar-sweep-hourly": {
        "task": "workers.live_tasks.live_calendar_sweep",
        "schedule": crontab(minute=48),
    },
    # CI Scientists Live — daily retention/GC at 03:20 UTC (quiet window): reclaim
    # finalized audio-chunk files from the live_media volume, purge old UNSHIPPED
    # event media, and report disk usage vs live_max_disk_gb. Degrades to a no-op.
    "live-media-janitor-daily": {
        "task": "workers.live_tasks.live_media_janitor",
        "schedule": crontab(minute=20, hour=3),
    },
}

# P4-A7 — the per-indication news beats (legacy 6 hardcoded, or 2 registry dispatchers) are chosen by
# the cutover flag at beat startup. Mutually exclusive: a feed is fetched by ONE path, never both.
celery_app.conf.beat_schedule.update(_periodic_feed_beats(feature_flags.flag('use_feed_dispatchers')))


if __name__ == "__main__":  # pragma: no cover
    celery_app.start()

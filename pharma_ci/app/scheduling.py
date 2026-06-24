"""Tier-aware scheduling helpers (P4-A4/A5) — the heart of the fan-out engine's load governor.

Today every indication fetches on a fixed ``crontab`` (six hardcoded beats, ``celery_app.py``). At
3,000 indications a fixed clock cannot dispatch that without colliding bursts. P4 replaces the per-
indication beats with a registry-driven dispatcher that, on each cheap tick, asks THIS module two
questions:

* ``select_due_indications(db, channel, now)`` — which enabled indications' tier cadence has elapsed
  since their last activity for this channel? The *due fraction* per tick stays small and roughly
  constant as the longtail grows, so dispatch cost is sub-linear in total indications (principle 5).
* ``jittered_offset(i, n, window_s)`` — spread ``n`` due fetches evenly across the cadence window with
  per-slot jitter, so 50 or 3,000 due fetches both fill the window smoothly and no second ever sees a
  3,000-request burst (the bot-detection guard the fixed ``i*5`` jitter can't scale to).

Pure + isolated: nothing calls these yet — the A2 dispatcher wiring + A1 beat deletion land later
behind the A7 cutover flag. ``is_due`` / ``jittered_offset`` are pure functions; ``select_due_*`` is the
only DB toucher (one indexed outer-join, batched — never N per-key round-trips).

NOTE: due-ness is keyed off the PER-CHANNEL ``feed_fetch_state.fetched_at`` stamp (set by
``filtering.record_fetch_attempt(db, feed_key, channel=...)``), NOT the single shared
``feed_filter_configs.last_fetch_at``. The shared stamp was a real bug: the publisher channel
fetches far more often than google (hot: 20 min vs 120 min), so its frequent stamping kept resetting
the shared timestamp below the google cadence and google NEVER ran. ``feed_filter_configs.last_fetch_at``
is retained purely as the UI's "Last fetch" stat. A feed with no per-channel row yet → ``last is None``
→ due immediately (so a newly-onboarded feed fetches on the next tick).
"""
from __future__ import annotations

import random
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.feed_fetch_state import FeedFetchState
from app.models.therapy_area import TherapyArea

# Minutes between fetches, keyed by (tier, channel). 'paused' is never selected; an unknown tier
# falls back to 'standard'. (r9 §2 P4-A4 / part-4.md:64-69.)
CADENCE_MINUTES: dict[tuple[str, str], int] = {
    ("hot", "publisher"): 20, ("standard", "publisher"): 120, ("longtail", "publisher"): 360,
    ("hot", "google"): 120,  ("standard", "google"): 360,  ("longtail", "google"): 720,
}
PAUSED = "paused"
_DEFAULT_TIER = "standard"

# P4-B7 landscape-sync cadence (days between CT.gov syncs) + P4-B6 pull-depth cap, by tier. The
# longtail syncs weekly at depth 80; hot daily at depth 400. 'paused' is never synced (cap 0).
SYNC_CADENCE_DAYS: dict[str, int] = {"hot": 1, "standard": 3, "longtail": 7}
SYNC_MAX_RESULTS: dict[str, int] = {"hot": 400, "standard": 200, "longtail": 80, "paused": 0}


def tier_max_results(tier: str | None) -> int:
    """P4-B6 — tier-scaled CT.gov pull depth (paused → 0; unknown tier → standard's 200)."""
    return SYNC_MAX_RESULTS.get(tier or _DEFAULT_TIER, SYNC_MAX_RESULTS[_DEFAULT_TIER])


def is_sync_due(tier: str | None, last: datetime | None, now: datetime) -> bool:
    """P4-B7 — True when this indication's tier SYNC cadence has elapsed since ``last_synced_at``.
    Paused → never; never-synced → due; unknown tier → standard cadence."""
    if tier == PAUSED:
        return False
    days = SYNC_CADENCE_DAYS.get(tier or _DEFAULT_TIER, SYNC_CADENCE_DAYS[_DEFAULT_TIER])
    if last is None:
        return True
    return (now - last) >= timedelta(days=days)


def select_due_sync(db: Session, now: datetime | None = None) -> list[str]:
    """P4-B7 — enabled indications whose tier sync-cadence has elapsed since ``last_synced_at`` (the
    landscape-sync due subset; longtail weekly, not daily). One indexed registry SELECT."""
    now = now or datetime.now(timezone.utc)
    rows = db.execute(
        select(TherapyArea.key, TherapyArea.activity_tier, TherapyArea.last_synced_at)
        .where(TherapyArea.enabled.is_(True), TherapyArea.status != "deprecated")
    ).all()
    return [key for key, tier, last in rows if is_sync_due(tier, last, now)]


# P4-C1 alert-rule sweep cadence (minutes between sweeps of a rule, by its tier). 0 = every sweep.
SWEEP_CADENCE_MINUTES: dict[str, int] = {"hot": 0, "standard": 180, "longtail": 720}

# P4-C7 max immediate alerts per (indication, sweep), by tier. Beyond this the overflow rolls to digest.
ALERT_CAP_PER_SWEEP: dict[str, int] = {"hot": 50, "standard": 20, "longtail": 5}


def over_alert_cap(fired_count: int, tier: str | None) -> bool:
    """P4-C7 — True when ``fired_count`` immediate alerts have already fired for an indication of this
    tier this sweep (so the next match should roll to the digest instead)."""
    ceiling = ALERT_CAP_PER_SWEEP.get(tier or _DEFAULT_TIER, ALERT_CAP_PER_SWEEP[_DEFAULT_TIER])
    return fired_count >= ceiling


def tier_map(db: Session) -> dict[str, str]:
    """``{indication_key: activity_tier}`` for every registry row — one batched read so per-rule /
    per-monitor tier lookups don't fan out into N queries at scale."""
    return {k: (t or _DEFAULT_TIER)
            for k, t in db.execute(select(TherapyArea.key, TherapyArea.activity_tier)).all()}


def is_sweep_due(tier: str | None, last: datetime | None, now: datetime) -> bool:
    """P4-C1 — True when a rule of this (fastest) tier is due to sweep: hot every sweep, standard ~3h,
    longtail ~12h since its last sweep. Paused → never; never-swept → due."""
    if tier == PAUSED:
        return False
    cad = SWEEP_CADENCE_MINUTES.get(tier or _DEFAULT_TIER, SWEEP_CADENCE_MINUTES[_DEFAULT_TIER])
    if cad <= 0 or last is None:
        return True
    return (now - last) >= timedelta(minutes=cad)


def is_sync_overdue(tier: str | None, last: datetime | None, now: datetime) -> bool:
    """P4-B8 — True when a sync is more than 2× its tier cadence behind (fell behind via failures/
    downtime → needs a catch-up sweep). Paused → never; never-synced enabled → overdue."""
    if tier == PAUSED:
        return False
    days = SYNC_CADENCE_DAYS.get(tier or _DEFAULT_TIER, SYNC_CADENCE_DAYS[_DEFAULT_TIER])
    if last is None:
        return True
    return (now - last) >= timedelta(days=2 * days)


def select_overdue_sync(db: Session, now: datetime | None = None) -> list[str]:
    """P4-B8 — enabled indications whose last sync is > 2× their tier cadence behind (the backfill /
    self-heal subset). A broken indication is caught up rather than abandoned."""
    now = now or datetime.now(timezone.utc)
    rows = db.execute(
        select(TherapyArea.key, TherapyArea.activity_tier, TherapyArea.last_synced_at)
        .where(TherapyArea.enabled.is_(True), TherapyArea.status != "deprecated")
    ).all()
    return [key for key, tier, last in rows if is_sync_overdue(tier, last, now)]


def cadence_minutes(tier: str | None, channel: str) -> int | None:
    """Cadence for a (tier, channel), or None if the tier is paused / the channel is unknown.
    An unknown (non-paused) tier falls back to the 'standard' cadence for the channel."""
    if tier == PAUSED:
        return None
    cad = CADENCE_MINUTES.get((tier or _DEFAULT_TIER, channel))
    if cad is None:
        cad = CADENCE_MINUTES.get((_DEFAULT_TIER, channel))  # unknown tier → standard (channel still gates)
    return cad


def is_due(tier: str | None, channel: str, last: datetime | None, now: datetime) -> bool:
    """True when this indication's tier cadence has elapsed since ``last`` activity on ``channel``.
    Paused → never; never-fetched (``last is None``) → due; unknown channel → not due (safe)."""
    cad = cadence_minutes(tier, channel)
    if cad is None:
        return False
    if last is None:
        return True
    return (now - last) >= timedelta(minutes=cad)


def jittered_offset(i: int, n: int, window_s: float) -> float:
    """A countdown (seconds) that places fetch ``i`` of ``n`` evenly across ``window_s`` with per-slot
    jitter, so the burst fills the whole window and never bunches on one second. Always in
    ``[0, window_s)`` — the last slot's max is ``((n-1)/n)·window + window/n = window`` (exclusive)."""
    n = max(n, 1)
    slot = window_s / n
    return (i / n) * window_s + random.uniform(0, slot)


def select_due_indications(db: Session, channel: str, now: datetime | None = None) -> list[str]:
    """Enabled indications whose ``channel`` tier-cadence has elapsed since their last fetch — the
    subset a dispatch tick should fan out (A2). One indexed outer-join (registry ⟕ filter-config),
    batched; the due fraction stays small as the longtail grows."""
    now = now or datetime.now(timezone.utc)
    rows = db.execute(
        select(TherapyArea.key, TherapyArea.activity_tier, FeedFetchState.fetched_at)
        .outerjoin(
            FeedFetchState,
            (FeedFetchState.feed_key == TherapyArea.key)
            & (FeedFetchState.channel == channel),
        )
        .where(TherapyArea.enabled.is_(True), TherapyArea.status != "deprecated")
    ).all()
    return [key for key, tier, last in rows if is_due(tier, channel, last, now)]


def record_scheduler_run(db: Session, channel: str, due_keys: list[str]) -> None:
    """P4-A8 — persist one dispatch-tick outcome (channel, due/dispatched count, per-tier breakdown).
    Best-effort: a logging failure must never break dispatch, so callers wrap loosely."""
    from app.models.scheduler_run import SchedulerRun

    breakdown: dict[str, int] = {}
    if due_keys:
        tiers = db.execute(
            select(TherapyArea.activity_tier).where(TherapyArea.key.in_(due_keys))
        ).scalars().all()
        for t in tiers:
            breakdown[t or _DEFAULT_TIER] = breakdown.get(t or _DEFAULT_TIER, 0) + 1
    db.add(SchedulerRun(channel=channel, due=len(due_keys), dispatched=len(due_keys),
                        tier_breakdown=breakdown))
    db.commit()


# P4-F8 freshness SLA — max acceptable staleness (hours) before a tier is flagged breached.
FRESHNESS_SLA_HOURS: dict[str, int] = {"hot": 2, "standard": 12, "longtail": 48}


def scheduling_health(db: Session, channel: str = "publisher", now: datetime | None = None) -> dict:
    """P4-A8/F8 — per-tier freshness rollup for ``/admin/scheduling/health``: for each tier, how many
    enabled indications, how many are due now, how many are OVERDUE (> 2× cadence), the oldest
    last-fetch, and an F8 freshness-SLA verdict (the oldest fetch breaching the tier's SLA, or any
    indication never fetched → breach). Constant-size (few tiers) regardless of indication count;
    ``healthy`` is the overall AND across tiers."""
    now = now or datetime.now(timezone.utc)
    rows = db.execute(
        select(TherapyArea.key, TherapyArea.activity_tier, FeedFetchState.fetched_at)
        .outerjoin(
            FeedFetchState,
            (FeedFetchState.feed_key == TherapyArea.key)
            & (FeedFetchState.channel == channel),
        )
        .where(TherapyArea.enabled.is_(True), TherapyArea.status != "deprecated")
    ).all()
    out: dict[str, dict] = {}
    never: dict[str, int] = {}
    for _key, tier, last in rows:
        t = tier or _DEFAULT_TIER
        b = out.setdefault(t, {"indications": 0, "due_now": 0, "overdue": 0, "oldest_fetch_at": None})
        b["indications"] += 1
        if last is None:
            never[t] = never.get(t, 0) + 1
        if is_due(tier, channel, last, now):
            b["due_now"] += 1
        cad = cadence_minutes(tier, channel)
        if cad and last and (now - last) > timedelta(minutes=2 * cad):
            b["overdue"] += 1
        if last and (b["oldest_fetch_at"] is None or last < b["oldest_fetch_at"]):
            b["oldest_fetch_at"] = last
    healthy = True
    for t, b in out.items():
        sla_h = FRESHNESS_SLA_HOURS.get(t, FRESHNESS_SLA_HOURS[_DEFAULT_TIER])
        oldest = b["oldest_fetch_at"]
        breach = bool(never.get(t)) or (oldest is not None and (now - oldest) > timedelta(hours=sla_h))
        b["sla_hours"] = sla_h
        b["sla_breach"] = breach
        if breach:
            healthy = False
        if oldest is not None:
            b["oldest_fetch_at"] = oldest.isoformat()
    return {"channel": channel, "healthy": healthy, "tiers": out}

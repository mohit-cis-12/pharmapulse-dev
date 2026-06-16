"""Unified alert rule engine (slice 3.2 — P039-S001/S012 + P043).

One engine, four verbs, over a *normalized candidate* shape so every change
source (trial-change grades, monitor diffs, catalyst slips) flows through the
same conditions / urgency / dedup logic:

* ``normalize_candidates`` — source adapters: map raw rows into the common
  candidate dict ``{source, key, entity_refs, event_type, change,
  materiality, terminal, occurred_at, summary, article_id}``.
* ``matches``              — does one candidate satisfy a rule's conditions?
  Default posture: materiality >= 50 fires; ``terminal_only`` rules bypass
  the materiality floor (a halt is definitionally material).
* ``preview``              — "this rule would have fired N times in the last
  30 days", side-effect free — the preview-before-enable surface that keeps
  users from turning on a firehose.
* ``sweep`` / ``flush_digest`` — the two scheduled passes: hourly sweep
  fires immediate rules as real-time Alerts (pending review — never
  auto-sent) and queues digest rules into ``alert_digest_items``; the daily
  flush rolls each rule's pending items into ONE digest Alert.

Dedup, by layer:
* immediate — skip if an Alert with the identical subject was created in the
  last 24h (the subject embeds rule name + candidate summary, so the same
  event re-detected within a day can't double-fire);
* digest    — skip if the same ``candidate_key`` is already queued unflushed
  for the rule (one event = one digest line, however many sweeps see it).
"""
from __future__ import annotations

from app import feature_flags

import hashlib
import logging
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.alert import Alert, AlertStatus, AlertType
from app.models.alert_rules import AlertDigestItem, AlertRule
from app.models.intelligence import Catalyst
from app.models.monitors import Monitor, MonitorEvent
from app.models.trial_change import TrialChange

logger = logging.getLogger(__name__)

SOURCES = ("trial_change", "monitor_hit", "catalyst_slip")

# The platform's default posture: a candidate below this materiality does not
# fire unless the rule explicitly lowers the bar.
DEFAULT_MIN_MATERIALITY = 50

# A status flip into one of these is a terminal halt (same set app/monitors.py
# and the trial-change grader treat as terminal).
TERMINAL_STATUSES = {"TERMINATED", "WITHDRAWN", "SUSPENDED"}

# Materiality grades for sources that don't carry their own score.
MONITOR_TERMINAL_MATERIALITY = 95   # watched study halted
MONITOR_FIELD_CHANGE_MATERIALITY = 60  # tracked field moved in a watched universe
MONITOR_MEMBERSHIP_MATERIALITY = 40    # study entered/left the watched universe
CATALYST_SLIP_MATERIALITY = 70         # a readout slipped >= 14 days

# How far back one sweep may look, however stale last_swept_at is — bounds the
# blast radius after downtime (a week-old backlog must not flood the queue).
SWEEP_LOOKBACK_CAP = timedelta(hours=24)

# Immediate-alert dedup window: the same subject can't fire twice within it.
IMMEDIATE_DEDUP_WINDOW = timedelta(hours=24)

_CANDIDATE_KEY_MAX = 128  # alert_digest_items.candidate_key length


def _clip_key(key: str) -> str:
    """Fit a dedup key into the column, keeping it stable: long keys keep a
    readable prefix + a hash of the full string (truncation alone could
    collide two distinct long keys)."""
    if len(key) <= _CANDIDATE_KEY_MAX:
        return key
    digest = hashlib.sha256(key.encode("utf-8")).hexdigest()[:16]
    return f"{key[: _CANDIDATE_KEY_MAX - 17]}:{digest}"


# ---------------------------------------------------------------------------
# Candidate normalization — one adapter per source.
# ---------------------------------------------------------------------------
def normalize_candidates(db: Session, source: str, since: datetime) -> list[dict]:
    """Map raw change rows created after ``since`` into normalized candidates.

    Every candidate is ``{source, key, entity_refs: {nct_id, asset,
    indication}, event_type, change: {field, old, new}, materiality, terminal,
    occurred_at, summary, article_id}`` — the one shape rules evaluate against.
    """
    if source == "trial_change":
        return _trial_change_candidates(db, since)
    if source == "monitor_hit":
        return _monitor_hit_candidates(db, since)
    if source == "catalyst_slip":
        return _catalyst_slip_candidates(db, since)
    raise ValueError(f"Unknown alert-rule source {source!r} (known: {', '.join(SOURCES)})")


def _trial_change_candidates(db: Session, since: datetime) -> list[dict]:
    """Graded trial-change rows — materiality comes straight off the grade."""
    rows = db.execute(
        select(TrialChange)
        .where(TrialChange.detected_at > since)
        .order_by(TrialChange.detected_at.asc())
    ).scalars().all()

    out: list[dict] = []
    for tc in rows:
        terminal = (
            tc.field == "status"
            and str(tc.new_value or "").strip().upper() in TERMINAL_STATUSES
        )
        label = tc.asset or tc.sponsor
        head = f"{tc.nct_id} ({label})" if label else tc.nct_id
        summary = (
            f"{head} {tc.field}: {tc.old_value or 'unknown'} → "
            f"{tc.new_value or 'unknown'} (materiality {tc.materiality})"
        )
        out.append({
            "source": "trial_change",
            "key": _clip_key(f"trial_change:{tc.nct_id}:{tc.field}:{tc.version_to}"),
            "entity_refs": {
                "nct_id": tc.nct_id,
                "asset": tc.asset,
                "indication": tc.indication,
            },
            "event_type": "terminal_halt" if terminal else "field_change",
            "change": {"field": tc.field, "old": tc.old_value, "new": tc.new_value},
            "materiality": int(tc.materiality or 0),
            "terminal": terminal,
            "occurred_at": tc.detected_at,
            "summary": summary,
            "article_id": tc.article_id,
        })
    return out


def _monitor_hit_candidates(db: Session, since: datetime) -> list[dict]:
    """Monitor diff events — graded here (the diff itself carries no score):
    terminal halt 95, tracked-field move 60, universe entry/exit 40."""
    rows = db.execute(
        select(MonitorEvent)
        .where(MonitorEvent.created_at > since)
        .order_by(MonitorEvent.created_at.asc())
    ).scalars().all()

    monitor_names: dict[uuid.UUID, str] = {}
    out: list[dict] = []
    for ev in rows:
        if ev.monitor_id not in monitor_names:
            monitor = db.get(Monitor, ev.monitor_id)
            monitor_names[ev.monitor_id] = monitor.name if monitor else "deleted monitor"
        name = monitor_names[ev.monitor_id]
        detail = ev.detail or {}

        if ev.kind == "field_change":
            terminal = bool(detail.get("terminal"))
            field, old, new = detail.get("field"), detail.get("old"), detail.get("new")
            materiality = (
                MONITOR_TERMINAL_MATERIALITY if terminal
                else MONITOR_FIELD_CHANGE_MATERIALITY
            )
            key = f"monitor_hit:{ev.monitor_id}:{ev.entity_key}:{field}:{new}"
            summary = (
                f"Monitor '{name}': {ev.entity_key} {field} "
                f"{old or 'unknown'} → {new or 'unknown'}"
                + (" [terminal]" if terminal else "")
            )
        else:  # added | removed
            terminal = False
            field = old = new = None
            materiality = MONITOR_MEMBERSHIP_MATERIALITY
            key = f"monitor_hit:{ev.monitor_id}:{ev.kind}:{ev.entity_key}"
            verb = "entered" if ev.kind == "added" else "left"
            summary = f"Monitor '{name}': {ev.entity_key} {verb} the watched universe"

        out.append({
            "source": "monitor_hit",
            "key": _clip_key(key),
            "entity_refs": {
                "nct_id": ev.entity_key,
                "asset": detail.get("asset"),
                "indication": detail.get("indication"),
            },
            "event_type": ev.kind,
            "change": {"field": field, "old": old, "new": new},
            "materiality": materiality,
            "terminal": terminal,
            "occurred_at": ev.run_at,
            "summary": summary,
            "article_id": None,
        })
    return out


def _catalyst_slip_candidates(db: Session, since: datetime) -> list[dict]:
    """Catalysts whose readout slipped (>= 14d push, flagged by the sync)."""
    rows = db.execute(
        select(Catalyst)
        .where(Catalyst.status == "slipped", Catalyst.updated_at > since)
        .order_by(Catalyst.updated_at.asc())
    ).scalars().all()

    out: list[dict] = []
    for c in rows:
        old = c.prev_event_date.isoformat() if c.prev_event_date else "unknown"
        new = c.event_date.isoformat() if c.event_date else "unknown"
        title = (c.title or "").strip()
        if len(title) > 120:
            title = title[:117] + "..."
        who = c.asset or c.company
        head = f"{title} ({who})" if who else title
        out.append({
            "source": "catalyst_slip",
            "key": _clip_key(f"catalyst_slip:{c.dedup_key}:{new}"),
            "entity_refs": {
                "nct_id": c.nct_id,
                "asset": c.asset,
                "indication": c.indication,
            },
            "event_type": "catalyst_slip",
            "change": {"field": "event_date", "old": old, "new": new},
            "materiality": CATALYST_SLIP_MATERIALITY,
            "terminal": False,
            "occurred_at": c.updated_at,
            "summary": f"Catalyst slipped: {head} — {old} → {new}",
            "article_id": c.article_id,
        })
    return out


# ---------------------------------------------------------------------------
# Condition matching.
# ---------------------------------------------------------------------------
def _conditions_of(rule: AlertRule | dict) -> dict:
    if isinstance(rule, dict):
        return rule.get("conditions") or {}
    return rule.conditions or {}


def matches(rule: AlertRule | dict, candidate: dict) -> bool:
    """Does ``candidate`` satisfy ``rule``'s conditions?

    * ``min_materiality`` — defaults to 50 (the platform posture). A
      ``terminal_only`` rule with no explicit floor bypasses it: a halt is
      material by definition, whatever the grader said.
    * ``terminal_only``   — only terminal halt events pass.
    * ``indications`` / ``fields`` — allowlists; empty/missing = any.
    """
    cond = _conditions_of(rule)

    terminal_only = bool(cond.get("terminal_only"))
    if terminal_only and not candidate.get("terminal"):
        return False

    explicit_min = cond.get("min_materiality")
    if explicit_min is not None:
        min_materiality = int(explicit_min)
    else:
        min_materiality = 0 if terminal_only else DEFAULT_MIN_MATERIALITY
    if int(candidate.get("materiality") or 0) < min_materiality:
        return False

    indications = cond.get("indications") or []
    if indications:
        cand_ind = (candidate.get("entity_refs") or {}).get("indication")
        allowed = {str(i).strip().upper() for i in indications}
        if not cand_ind or str(cand_ind).strip().upper() not in allowed:
            return False

    fields = cond.get("fields") or []
    if fields:
        cand_field = (candidate.get("change") or {}).get("field")
        if not cand_field or cand_field not in set(fields):
            return False

    return True


# ---------------------------------------------------------------------------
# Preview — backtest a (possibly unsaved) rule, zero side effects.
# ---------------------------------------------------------------------------
def preview(db: Session, rule_like: dict, days: int = 30) -> dict:
    """'Would have fired N times in the last ``days`` days' — run the window's
    candidates through ``matches`` without creating anything."""
    source = rule_like.get("source")
    since = datetime.now(timezone.utc) - timedelta(days=days)
    candidates = normalize_candidates(db, source, since)
    matched = [c for c in candidates if matches(rule_like, c)]
    return {
        "source": source,
        "days": days,
        "count": len(matched),
        "sample": [c["summary"] for c in matched[:10]],
    }


# ---------------------------------------------------------------------------
# Sweep — the hourly pass: fire immediate, queue digest.
# ---------------------------------------------------------------------------
def _candidate_detail(candidate: dict) -> dict:
    """JSON-serializable copy of a candidate for digest-item / body storage."""
    occurred = candidate.get("occurred_at")
    article_id = candidate.get("article_id")
    return {
        "source": candidate.get("source"),
        "key": candidate.get("key"),
        "entity_refs": candidate.get("entity_refs"),
        "event_type": candidate.get("event_type"),
        "change": candidate.get("change"),
        "materiality": candidate.get("materiality"),
        "terminal": candidate.get("terminal"),
        "occurred_at": occurred.isoformat() if occurred else None,
        "article_id": str(article_id) if article_id else None,
    }


def _candidate_body(rule: AlertRule, candidate: dict) -> str:
    """Human-readable alert body for an immediate firing."""
    refs = candidate.get("entity_refs") or {}
    change = candidate.get("change") or {}
    entity = " · ".join(str(v) for v in (refs.get("nct_id"), refs.get("asset"), refs.get("indication")) if v)
    occurred = candidate.get("occurred_at")
    lines = [
        candidate.get("summary") or "",
        "",
        f"Rule: {rule.name}",
        f"Source: {candidate.get('source')}",
        f"Event: {candidate.get('event_type')}",
    ]
    if entity:
        lines.append(f"Entity: {entity}")
    if change.get("field"):
        lines.append(
            f"Change: {change['field']}: {change.get('old') or 'unknown'} → "
            f"{change.get('new') or 'unknown'}"
        )
    lines.append(f"Materiality: {candidate.get('materiality')}")
    if candidate.get("terminal"):
        lines.append("Terminal event: yes")
    if occurred:
        lines.append(f"Occurred: {occurred.isoformat()}")
    return "\n".join(lines)


def _fire_immediate(
    db: Session, rule: AlertRule, candidate: dict, now: datetime, seen: set[str]
) -> int:
    """Create one pending-review real-time Alert — unless the identical
    subject already fired within the dedup window (or earlier in this very
    sweep: the session doesn't autoflush, so the SELECT can't see pending
    adds — ``seen`` covers the in-sweep window)."""
    subject = f"[Rule] {rule.name}: {candidate['summary']}"[:512]
    if subject in seen:
        return 0
    exists = db.execute(
        select(Alert.id).where(
            Alert.subject == subject,
            Alert.created_at >= now - IMMEDIATE_DEDUP_WINDOW,
        )
    ).first()
    if exists is not None:
        return 0
    seen.add(subject)
    db.add(Alert(
        article_id=candidate.get("article_id"),
        alert_type=AlertType.real_time,
        subject=subject,
        body_text=_candidate_body(rule, candidate),
        status=AlertStatus.pending_review,
        # Rule matches are deterministic — no LLM confidence to gate on.
        confidence_threshold_passed=True,
    ))
    return 1


def _queue_digest(db: Session, rule: AlertRule, candidate: dict, seen: set[str]) -> int:
    """Queue one digest item — unless the same candidate_key is already
    pending (unflushed) for this rule, or was queued earlier in this sweep
    (no autoflush — pending adds are invisible to the SELECT)."""
    candidate_key = _clip_key(candidate["key"])
    if candidate_key in seen:
        return 0
    exists = db.execute(
        select(AlertDigestItem.id).where(
            AlertDigestItem.rule_id == rule.id,
            AlertDigestItem.candidate_key == candidate_key,
            AlertDigestItem.flushed_at.is_(None),
        )
    ).first()
    if exists is not None:
        return 0
    seen.add(candidate_key)
    db.add(AlertDigestItem(
        rule_id=rule.id,
        candidate_key=candidate_key,
        summary=candidate["summary"],
        detail=_candidate_detail(candidate),
        occurred_at=candidate.get("occurred_at"),
    ))
    return 1


_TIER_ORDER = {"hot": 0, "standard": 1, "longtail": 2, "paused": 3}


def _cross_indication_dup(candidate: dict, fired_clusters: set[str]) -> bool:
    """P4-C9 — True when this candidate's (indication-independent) cluster key already fired an
    immediate alert this sweep, i.e. the SAME underlying event was already alerted under another
    indication's rule. Empty/absent key → never a dup (fire)."""
    ckey = candidate.get("key")
    return bool(ckey) and ckey in fired_clusters


def _rule_effective_tier(rule: AlertRule, tiers: dict[str, str]) -> str:
    """P4-C1 — a rule's sweep tier = the FASTEST tier among its ``conditions.indications`` (so a rule
    touching a hot indication sweeps at hot cadence); a global rule (no indications listed) is 'hot'
    and never throttled."""
    inds = (rule.conditions or {}).get("indications") or []
    if not inds:
        return "hot"
    cand = [tiers.get(str(i).upper(), "standard") for i in inds]
    return min(cand, key=lambda t: _TIER_ORDER.get(t, 1))


def sweep(db: Session) -> dict:
    """Evaluate every enabled rule against its source's new candidates.

    Per-rule isolation: each rule commits on its own and a failure rolls back
    only that rule's work — one bad rule never blocks the rest. The lookback
    is capped at 24h so a stale ``last_swept_at`` (downtime) can't flood the
    review queue with a week of backlog.

    P4-C1: when ``tier_sweep_cadence`` is on, a rule is skipped this sweep unless its tier cadence
    (by ``_rule_effective_tier``) has elapsed since its ``last_swept_at`` — bounding the sweep at scale.
    """
    from app.config import settings
    from app.scheduling import is_sweep_due, over_alert_cap, tier_map

    now = datetime.now(timezone.utc)
    cap = now - SWEEP_LOOKBACK_CAP
    rules = db.execute(
        select(AlertRule).where(AlertRule.enabled.is_(True)).order_by(AlertRule.created_at.asc())
    ).scalars().all()

    from app.indications import get_enabled_keys
    live_keys = {k.upper() for k in get_enabled_keys(db)}  # deprecation off-switch (cached, no fan-out)

    tiers = tier_map(db) if (feature_flags.flag('tier_sweep_cadence') or feature_flags.flag('tier_alert_cap')) else {}
    fired_immediate = 0
    queued_digest = 0
    candidates_seen = 0
    errors = 0
    skipped_not_due = 0
    skipped_deprecated = 0
    capped_to_digest = 0
    deduped_cross_indication = 0
    fired_by_ind: dict[str, int] = {}  # P4-C7 per-(indication, sweep) immediate-fire counter
    fired_clusters: set[str] = set()   # P4-C9 cross-indication cluster keys fired this sweep
    cache: dict[tuple[str, datetime], list[dict]] = {}

    for rule in rules:
        if feature_flags.flag('tier_sweep_cadence') and not is_sweep_due(
            _rule_effective_tier(rule, tiers), rule.last_swept_at, now
        ):
            skipped_not_due += 1
            continue
        try:
            since = rule.last_swept_at or cap
            if since < cap:
                since = cap
            cache_key = (rule.source, since)
            if cache_key not in cache:
                cache[cache_key] = normalize_candidates(db, rule.source, since)
            candidates = cache[cache_key]
            candidates_seen += len(candidates)

            seen: set[str] = set()
            for candidate in candidates:
                if not matches(rule, candidate):
                    continue
                # the indication lives under entity_refs (same accessor matches() uses); deprecation /
                # disabling is a uniform engine off-switch — a retired indication's signal stops firing
                # (immediate AND digest), consistent with the scheduler/sync/canonical-reader gates.
                ind = (candidate.get("entity_refs") or {}).get("indication")
                if ind and str(ind).strip().upper() not in live_keys:
                    skipped_deprecated += 1
                    continue
                if rule.urgency == "immediate":
                    if feature_flags.flag('cross_indication_dedup') and _cross_indication_dup(candidate, fired_clusters):
                        # P4-C9: this exact event already fired this sweep (under another indication) —
                        # one deal/readout across N indications = ONE alert, not N.
                        deduped_cross_indication += 1
                        continue
                    if (feature_flags.flag('tier_alert_cap') and ind
                            and over_alert_cap(fired_by_ind.get(ind, 0),
                                               tiers.get(str(ind).upper(), "standard"))):
                        # P4-C7: this indication hit its per-sweep immediate ceiling — roll to digest
                        # (nothing lost; the daily flush collapses it) instead of flooding reviewers.
                        queued_digest += _queue_digest(db, rule, candidate, seen)
                        capped_to_digest += 1
                    else:
                        fired = _fire_immediate(db, rule, candidate, now, seen)
                        fired_immediate += fired
                        if fired:
                            if ind:
                                fired_by_ind[ind] = fired_by_ind.get(ind, 0) + 1
                            if candidate.get("key"):
                                fired_clusters.add(candidate["key"])  # P4-C9 cross-indication anchor
                else:
                    queued_digest += _queue_digest(db, rule, candidate, seen)

            rule.last_swept_at = now
            db.commit()
        except Exception as exc:  # noqa: BLE001
            db.rollback()
            errors += 1
            logger.warning("alert rule %s (%s) sweep failed: %s", rule.id, rule.name, exc)

    result = {
        "rules": len(rules),
        "candidates": candidates_seen,
        "fired_immediate": fired_immediate,
        "queued_digest": queued_digest,
        "errors": errors,
        "skipped_not_due": skipped_not_due,
        "skipped_deprecated": skipped_deprecated,
        "capped_to_digest": capped_to_digest,
        "deduped_cross_indication": deduped_cross_indication,
    }
    logger.info("alert-rules sweep done: %s", result)
    return result


# ---------------------------------------------------------------------------
# Flush — the daily pass: one digest Alert per rule with pending items.
# ---------------------------------------------------------------------------
def _digest_item_indication(item: "AlertDigestItem") -> str:
    """The indication an unflushed digest item belongs to (from its stored candidate detail)."""
    return ((item.detail or {}).get("indication") or "(unassigned)")


def group_digest_items(items, by_indication: bool) -> dict:
    """P4-C8 — group unflushed digest items either by rule (default) or by INDICATION. Returns
    ``{("rule", rule_id) | ("ind", indication): [items]}`` — pure, so it's testable without the
    side-effecting flush."""
    groups: dict = {}
    for item in items:
        key = (("ind", _digest_item_indication(item)) if by_indication
               else ("rule", item.rule_id))
        groups.setdefault(key, []).append(item)
    return groups


def flush_digest(db: Session) -> dict:
    """Roll every unflushed digest item into ONE pending-review digest Alert per rule (default), then
    stamp ``flushed_at``. P4-C8: with ``digest_rollup_by_indication`` on, group by INDICATION instead
    (one rolled-up digest per indication across all rules). Items whose rule was deleted are stamped
    flushed without an Alert so they never pile up.
    """
    from app.config import settings

    now = datetime.now(timezone.utc)
    items = db.execute(
        select(AlertDigestItem)
        .where(AlertDigestItem.flushed_at.is_(None))
        .order_by(AlertDigestItem.occurred_at.asc().nullslast(), AlertDigestItem.created_at.asc())
    ).scalars().all()

    groups = group_digest_items(items, feature_flags.flag('digest_rollup_by_indication'))

    digests_created = 0
    flushed = 0
    for (kind, gid), group_items in groups.items():
        body_text = "\n".join(f"• {item.summary}" for item in group_items)
        if kind == "ind":
            db.add(Alert(
                article_id=None, alert_type=AlertType.digest,
                subject=f"[Digest] {gid}: {len(group_items)} items"[:512],
                body_text=body_text, status=AlertStatus.pending_review,
            ))
            digests_created += 1
        else:  # ("rule", rule_id)
            rule = db.get(AlertRule, gid)
            if rule is not None:
                db.add(Alert(
                    article_id=None, alert_type=AlertType.digest,
                    subject=f"[Digest] {rule.name}: {len(group_items)} items"[:512],
                    body_text=body_text, status=AlertStatus.pending_review,
                ))
                digests_created += 1
            else:
                logger.warning(
                    "flush_digest: rule %s gone — flushing %d orphaned item(s) without an alert",
                    gid, len(group_items),
                )
        for item in group_items:
            item.flushed_at = now
            flushed += 1

    db.commit()
    result = {"digests_created": digests_created, "items": flushed}
    logger.info("alert-digest flush done: %s", result)
    return result

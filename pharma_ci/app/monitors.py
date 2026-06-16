"""Monitor evaluation engine (slice 3.1 — P022-S001 / P038-S001).

One function, ``evaluate(db, monitor)``: re-run the monitor's screen through
the shared screening engine (the same ``run_screen`` the live screener uses —
one screen object, used live and scheduled), snapshot the result identities,
and diff against the previous snapshot:

* **added / removed** — set diff on stable entity keys (nct_id for trials),
  identity-based, never row-position-based.
* **field_change**    — per-key diff of the tracked fields (status,
  phase_rank, primary_completion_date) for entities present in both runs.
  A status flip into TERMINATED/SUSPENDED/WITHDRAWN is flagged terminal and
  also emits a ``Signal`` (signal_type='monitor_hit') into the existing
  what-changed feed/bell — monitors funnel into the one alert pipeline.

The first run is the baseline: state is persisted, no events fire. An
unchanged ``result_hash`` short-circuits (no new state row, no events), so
hourly monitors over slow-moving universes don't grow ``monitor_states``.
"""
from __future__ import annotations

import hashlib
import json
import logging
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.intelligence import Signal
from app.models.monitors import Monitor, MonitorEvent, MonitorState
from app.screening.model import FilterGroup, ScreenRequest
from app.screening.run import run_screen

logger = logging.getLogger(__name__)

# How many rows a monitor run snapshots (the screening engine's max page).
MONITOR_LIMIT = 200

# entity_type -> the row column that is the stable entity key.
ENTITY_KEYS: dict[str, str] = {"trial": "nct_id", "investigator": "name"}

# Per-key fields diffed run-over-run (field_change events).
TRACKED_FIELDS = ("status", "phase_rank", "primary_completion_date")

# A status flip into one of these is a terminal halt -> Signal emission.
TERMINAL_STATUSES = {"TERMINATED", "SUSPENDED", "WITHDRAWN"}


def _result_hash(keys: list[str], key_fields: dict[str, dict]) -> str:
    """Deterministic sha256 over identities + tracked fields (64 hex chars)."""
    payload = json.dumps([keys, key_fields], sort_keys=True, default=str)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _snapshot(db: Session, monitor: Monitor) -> tuple[list[str], dict[str, dict], dict[str, dict], int]:
    """Run the monitor's screen → (sorted keys, key->tracked fields, key->row, total)."""
    req = ScreenRequest(
        entity_type=monitor.entity_type,
        filter=FilterGroup.model_validate(monitor.filter) if monitor.filter else None,
        limit=MONITOR_LIMIT,
    )
    result = run_screen(db, req)
    key_col = ENTITY_KEYS.get(monitor.entity_type, "nct_id")
    rows_by_key: dict[str, dict] = {}
    for row in result["rows"]:
        key = row.get(key_col)
        if key:
            rows_by_key[str(key)] = row
    keys = sorted(rows_by_key)
    key_fields = {k: {f: rows_by_key[k].get(f) for f in TRACKED_FIELDS} for k in keys}
    return keys, key_fields, rows_by_key, int(result["total"])


def _emit_terminal_signal(
    db: Session, monitor: Monitor, key: str, field: str, old, new, row: dict | None
) -> None:
    """Surface a terminal halt in a watched universe in the what-changed feed/bell."""
    dedup = f"monitor:{monitor.id}:{key}:{field}:{new}"
    if db.execute(select(Signal.id).where(Signal.dedup_key == dedup)).first():
        return
    row = row or {}
    status_word = str(new).lower().replace("_", " ")
    db.add(Signal(
        signal_type="monitor_hit",
        entity_type=monitor.entity_type,
        entity_value=key,
        asset=row.get("asset"),
        indication=row.get("indication"),
        # A user-defined watch firing on a halt outranks the generic
        # trial_status_change detector (3.0 + rank*0.4) — same shape, +1 base.
        score=round(4.0 + (row.get("phase_rank") or 0) * 0.4, 2),
        title=f"Monitor '{monitor.name}': {row.get('asset') or key} {status_word}",
        why=f"Watched study {key} flipped {field} from {old or 'unknown'} to {new}.",
        url=row.get("url"),
        meta={
            "kind": "monitor_hit",
            "monitor_id": str(monitor.id),
            "entity_key": key,
            "field": field,
            "old": old,
            "new": new,
        },
        dedup_key=dedup,
    ))


def evaluate(db: Session, monitor: Monitor) -> dict:
    """Run one monitor: screen → snapshot → diff → events/signals. Commits.

    Returns ``{added, removed, field_changes: [{key, field, old, new[, terminal]}],
    total}`` plus ``baseline`` (first run — state only, no events) and ``run_at``.
    """
    now = datetime.now(timezone.utc)
    keys, key_fields, rows_by_key, total = _snapshot(db, monitor)
    new_hash = _result_hash(keys, key_fields)

    prev = db.execute(
        select(MonitorState)
        .where(MonitorState.monitor_id == monitor.id)
        .order_by(MonitorState.run_at.desc())
        .limit(1)
    ).scalar_one_or_none()

    out: dict = {
        "monitor_id": str(monitor.id),
        "run_at": now.isoformat(),
        "added": [],
        "removed": [],
        "field_changes": [],
        "total": total,
        "baseline": prev is None,
    }

    # No-change short-circuit: identical hash means identical identities +
    # tracked fields — record the run time only (keeps monitor_states lean).
    if prev is not None and prev.result_hash == new_hash:
        monitor.last_run_at = now
        db.commit()
        return out

    events: list[MonitorEvent] = []
    if prev is not None:
        prev_fields: dict[str, dict] = prev.key_fields or {}
        prev_keys = set(prev.result_keys or [])
        cur_keys = set(keys)

        out["added"] = sorted(cur_keys - prev_keys)
        out["removed"] = sorted(prev_keys - cur_keys)
        for k in out["added"]:
            events.append(MonitorEvent(
                monitor_id=monitor.id, run_at=now, kind="added",
                entity_key=k, detail=key_fields.get(k),
            ))
        for k in out["removed"]:
            events.append(MonitorEvent(
                monitor_id=monitor.id, run_at=now, kind="removed",
                entity_key=k, detail=prev_fields.get(k),
            ))

        for k in sorted(cur_keys & prev_keys):
            old_f = prev_fields.get(k) or {}
            new_f = key_fields.get(k) or {}
            for field in TRACKED_FIELDS:
                old, new = old_f.get(field), new_f.get(field)
                if old == new:
                    continue
                terminal = field == "status" and str(new) in TERMINAL_STATUSES
                detail = {"field": field, "old": old, "new": new}
                if terminal:
                    detail["terminal"] = True
                events.append(MonitorEvent(
                    monitor_id=monitor.id, run_at=now, kind="field_change",
                    entity_key=k, detail=detail,
                ))
                change = {"key": k, "field": field, "old": old, "new": new}
                if terminal:
                    change["terminal"] = True
                    _emit_terminal_signal(db, monitor, k, field, old, new, rows_by_key.get(k))
                out["field_changes"].append(change)

    db.add(MonitorState(
        monitor_id=monitor.id, run_at=now,
        result_keys=keys, key_fields=key_fields, result_hash=new_hash,
    ))
    db.add_all(events)
    monitor.last_run_at = now
    db.commit()

    if events:
        logger.info(
            "monitor %s (%s): +%d -%d ~%d of %d",
            monitor.id, monitor.name,
            len(out["added"]), len(out["removed"]), len(out["field_changes"]), total,
        )
    return out

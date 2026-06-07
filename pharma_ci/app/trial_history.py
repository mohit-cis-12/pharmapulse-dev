"""CT.gov record-history client + change recorder (Phase 3).

ClinicalTrials.gov exposes a per-study version history at
``/api/int/studies/{nct}/history`` (a timeline of versions with the status and
changed-module labels at each) and ``/history/{version}`` (the full study record
at that version). We use the timeline for cheap, complete status-transition
detection, and fetch the last two full version docs for richer field diffs
(enrollment, dates, sites, sponsor, endpoints) via :mod:`app.trial_diff`.

``record_changes_for_trial`` is the persistence entrypoint: it writes
``trial_versions`` snapshots and graded ``trial_changes`` rows (idempotent — the
``(nct, field, version_to)`` unique key makes re-runs safe).
"""
from __future__ import annotations

import datetime as _dt
import hashlib
import json
import logging

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.trial_change import TrialChange, TrialVersion
from app.trial_diff import diff_and_grade, grade, normalize_snapshot

logger = logging.getLogger(__name__)

_HIST = "https://clinicaltrials.gov/api/int/studies/{nct}/history"
_VER = "https://clinicaltrials.gov/api/int/studies/{nct}/history/{ver}"
_TIMEOUT = 20.0
_HEADERS = {"Accept": "application/json", "User-Agent": "pharma-ci-intel/1.0"}


def _to_date(s: str | None):
    if not s:
        return None
    try:
        return _dt.date.fromisoformat(s[:10])
    except (ValueError, TypeError):
        return None


def fetch_history(nct: str) -> list[dict]:
    """Return the version timeline: [{version, date, status, modules}], oldest→newest."""
    r = httpx.get(_HIST.format(nct=nct), headers=_HEADERS, timeout=_TIMEOUT)
    r.raise_for_status()
    data = r.json()
    out = []
    for c in data.get("changes") or []:
        out.append({
            "version": c.get("version"),
            "date": c.get("date"),
            "status": c.get("status"),
            "modules": c.get("moduleLabels") or [],
        })
    out.sort(key=lambda x: (x["version"] if x["version"] is not None else -1))
    return out


def fetch_version_snapshot(nct: str, version: int) -> dict | None:
    """Fetch one historical version and normalize it to a diff snapshot."""
    r = httpx.get(_VER.format(nct=nct, ver=version), headers=_HEADERS, timeout=_TIMEOUT)
    r.raise_for_status()
    study = (r.json() or {}).get("study")
    if not study:
        return None
    return normalize_snapshot(study)


def _status_transitions(timeline: list[dict]) -> list[dict]:
    """Status changes across the whole history (cheap; no full-doc fetch)."""
    out: list[dict] = []
    prev = None
    for entry in timeline:
        st = entry.get("status")
        if prev is not None and st and st != prev["status"]:
            out.append({
                "field": "status",
                "old_value": prev["status"],
                "new_value": st,
                "direction": "flip",
                "magnitude": None,
                "version_from": prev["version"],
                "version_to": entry["version"],
                "version_from_date": prev["date"],
                "version_to_date": entry["date"],
            })
        prev = entry
    return out


def _hash_snapshot(snap: dict) -> str:
    return hashlib.sha256(json.dumps(snap, sort_keys=True, default=str).encode()).hexdigest()


def _upsert_version(db: Session, nct: str, version: int, date: str | None, snap: dict) -> None:
    existing = db.execute(
        select(TrialVersion).where(
            TrialVersion.nct_id == nct, TrialVersion.version_no == version
        )
    ).scalar_one_or_none()
    if existing:
        existing.snapshot = snap
        existing.version_date = _to_date(date)
        existing.content_hash = _hash_snapshot(snap)
    else:
        db.add(TrialVersion(
            nct_id=nct, version_no=version, version_date=_to_date(date),
            snapshot=snap, content_hash=_hash_snapshot(snap),
        ))
        # Flush so a later upsert of the same (nct, version) in this same
        # transaction sees it and takes the update path (no duplicate insert).
        db.flush()


def _upsert_change(db: Session, nct: str, change: dict, *, indication, asset, sponsor, title) -> bool:
    """Insert/update a TrialChange keyed by (nct, field, version_to). Returns True if new."""
    vto = change.get("version_to")
    existing = db.execute(
        select(TrialChange).where(
            TrialChange.nct_id == nct,
            TrialChange.field == change["field"],
            TrialChange.version_to == vto,
        )
    ).scalar_one_or_none()
    row = existing or TrialChange(nct_id=nct, field=change["field"], version_to=vto)
    row.indication = indication
    row.asset = asset
    row.sponsor = sponsor
    row.title = title
    row.old_value = None if change.get("old_value") is None else str(change.get("old_value"))
    row.new_value = None if change.get("new_value") is None else str(change.get("new_value"))
    row.magnitude = change.get("magnitude")
    row.direction = change.get("direction")
    row.materiality = int(change.get("materiality") or 0)
    row.so_what = change.get("so_what")
    row.version_from = change.get("version_from")
    row.version_from_date = _to_date(change.get("version_from_date"))
    row.version_to_date = _to_date(change.get("version_to_date"))
    if existing is None:
        db.add(row)
        return True
    return False


def record_changes_for_trial(
    db: Session, nct: str, *, indication=None, asset=None, sponsor=None, title=None,
    deep: bool = True,
) -> int:
    """Detect + persist changes for one trial. Returns count of new change rows.

    * Status transitions across the FULL history (one request).
    * If ``deep``, also diff the last two full version docs for enrollment /
      dates / sites / sponsor / endpoints (two more requests).
    """
    try:
        return _record(db, nct, indication=indication, asset=asset, sponsor=sponsor, title=title, deep=deep)
    except Exception:
        db.rollback()
        raise


def _record(db, nct, *, indication, asset, sponsor, title, deep) -> int:
    timeline = fetch_history(nct)
    if not timeline:
        return 0
    latest = timeline[-1]
    new_count = 0

    # Status timeline (graded). version_to_date is the REAL change date.
    for tr in _status_transitions(timeline):
        g = grade(tr, indication)
        g.update({k: tr[k] for k in ("version_from", "version_to", "version_from_date", "version_to_date")})
        if _upsert_change(db, nct, g, indication=indication, asset=asset, sponsor=sponsor, title=title):
            new_count += 1

    # Deep diff of the last two versions for non-status fields.
    latest_snap = None
    if deep and len(timeline) >= 2:
        prev_v, cur_v = timeline[-2], timeline[-1]
        try:
            old_snap = fetch_version_snapshot(nct, prev_v["version"])
            new_snap = fetch_version_snapshot(nct, cur_v["version"])
        except Exception as exc:  # noqa: BLE001
            logger.warning("trial history deep-diff failed for %s: %s", nct, exc)
            old_snap = new_snap = None
        if old_snap and new_snap:
            latest_snap = new_snap
            _upsert_version(db, nct, prev_v["version"], prev_v["date"], old_snap)
            _upsert_version(db, nct, cur_v["version"], cur_v["date"], new_snap)
            for c in diff_and_grade(old_snap, new_snap, indication):
                if c["field"] == "status":
                    continue  # handled by the timeline above
                c["version_from"] = prev_v["version"]
                c["version_to"] = cur_v["version"]
                c["version_from_date"] = prev_v["date"]
                c["version_to_date"] = cur_v["date"]
                if _upsert_change(db, nct, c, indication=indication, asset=asset, sponsor=sponsor, title=title):
                    new_count += 1

    # Ensure at least the latest version snapshot is stored.
    if latest_snap is None:
        try:
            latest_snap = fetch_version_snapshot(nct, latest["version"])
        except Exception:  # noqa: BLE001
            latest_snap = None
    if latest_snap:
        _upsert_version(db, nct, latest["version"], latest["date"], latest_snap)

    db.commit()
    return new_count

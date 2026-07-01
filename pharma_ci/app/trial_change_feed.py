"""Surface graded CT.gov trial changes ONTO the trial-update items the feed
already captures — inline, no separate feed items, no separate page.

The news feed already captures CT.gov trial updates as ordinary articles (the
bookmark connector, ``crawler/clinicaltrials.py``). This module is the read-side
bridge that attaches the EXACT version-to-version change (status flip, primary /
overall completion + start date moves, enrollment, locations, …) to those SAME
articles, matched by the trial's NCT id. The feed row and the article page then
render the diff in place.

The change DATA is produced by the existing detector
(``app/trial_history.record_changes_for_trial`` → ``app/trial_diff``) and stored
in ``trial_changes``; here we only READ the most-recent material version bump for
a trial and shape it as a :class:`~app.schemas.feed.TrialChangeSidecar`.
``compute_changes_for_trial`` is the thin, never-raising wrapper the daily
detector / backfill use to scrape a captured trial's history on demand.
"""
from __future__ import annotations

import logging
import re

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.trial_change import TrialChange
from app.schemas.feed import TrialChangeField, TrialChangeSidecar

logger = logging.getLogger(__name__)

# Only changes at/above this score surface in the feed (status TERMINATED grades
# 95, a date slip 78, an enrollment cut 75 … a trivial eligibility tweak ~42 is
# not shown).
DEFAULT_MIN_MATERIALITY = 50

_NCT_RE = re.compile(r"(NCT\d{8})", re.IGNORECASE)


def extract_nct(*texts: str | None) -> str | None:
    """First NCT id found in any of the given strings (URL/title), upper-cased."""
    for t in texts:
        if not t:
            continue
        m = _NCT_RE.search(t)
        if m:
            return m.group(1).upper()
    return None


def _sidecar_from_rows(rows: list[TrialChange]) -> TrialChangeSidecar:
    """Shape one version bump's change rows (most-material first) into a sidecar."""
    rows = sorted(rows, key=lambda r: (r.materiality or 0), reverse=True)
    top = rows[0]
    vfroms = [r.version_from for r in rows if r.version_from is not None]
    return TrialChangeSidecar(
        nct_id=top.nct_id,
        version_from=min(vfroms) if vfroms else top.version_from,
        version_to=top.version_to,
        version_from_date=top.version_from_date.isoformat() if top.version_from_date else None,
        version_to_date=top.version_to_date.isoformat() if top.version_to_date else None,
        changes=[
            TrialChangeField(
                field=r.field,
                old_value=r.old_value,
                new_value=r.new_value,
                magnitude=r.magnitude,
                direction=r.direction,
                materiality=r.materiality or 0,
                so_what=r.so_what,
            )
            for r in rows
        ],
    )


def latest_sidecars_from_rows(rows) -> dict:
    """Pure (no DB): ``{nct_id: TrialChangeSidecar}`` for the MOST-RECENT version
    bump of each NCT, given already-fetched ``TrialChange`` rows. Rows without a
    ``version_to`` are ignored. Kept separate from the DB query so the grouping /
    latest-version / most-material-first logic is unit-testable offline."""
    by_nct: dict = {}
    for r in rows:
        if r.version_to is None:
            continue
        by_nct.setdefault(r.nct_id, {}).setdefault(r.version_to, []).append(r)
    out: dict = {}
    for nct, bumps in by_nct.items():
        latest_v = max(bumps.keys())  # version_to is the CT.gov version number
        out[nct] = _sidecar_from_rows(bumps[latest_v])
    return out


def sidecars_for_ncts(
    db: Session, ncts, *, min_materiality: int = DEFAULT_MIN_MATERIALITY
) -> dict:
    """``{nct_id: TrialChangeSidecar}`` for the MOST-RECENT material version bump
    of each NCT (the change that the latest feed capture reflects). NCTs with no
    material change are absent. One query for the whole page."""
    keys = sorted({(n or "").upper() for n in (ncts or []) if n})
    if not keys:
        return {}
    rows = db.execute(
        select(TrialChange).where(
            TrialChange.nct_id.in_(keys),
            TrialChange.materiality >= min_materiality,
            TrialChange.version_to.isnot(None),
        )
    ).scalars().all()
    return latest_sidecars_from_rows(rows)


def sidecar_for_nct(
    db: Session, nct: str, *, min_materiality: int = DEFAULT_MIN_MATERIALITY
) -> TrialChangeSidecar | None:
    """The most-recent material version-bump sidecar for one trial, or None."""
    return sidecars_for_ncts(db, [nct], min_materiality=min_materiality).get(
        (nct or "").upper()
    )


def compute_changes_for_trial(
    db: Session, nct: str, *, indication=None, asset=None, sponsor=None, title=None
) -> int:
    """Best-effort: scrape CT.gov record history for ONE captured trial and
    persist its graded changes, so the feed item can show the exact diff. Wraps
    :func:`app.trial_history.record_changes_for_trial`; never raises."""
    try:
        from app.trial_history import record_changes_for_trial

        return record_changes_for_trial(
            db, nct.upper(), indication=indication, asset=asset,
            sponsor=sponsor, title=title, deep=True,
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning("compute_changes_for_trial %s failed: %s", nct, exc)
        try:
            db.rollback()
        except Exception:  # noqa: BLE001
            pass
        return 0

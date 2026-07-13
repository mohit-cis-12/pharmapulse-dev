"""Authoritative regulatory catalysts + source precedence (slice 4.2).

D11 P076 S006 (AdComm/PDUFA ingest) + D05 P035 S001 (regulatory calendar): the
most market-moving pharma events are agency-scheduled, and today the calendar
partly guesses them from news. This module is the write path for **confirmed**
regulatory dates and the rule that makes them win:

* ``SOURCE_RANK`` — fda (authoritative) > ct_gov (registry) > corpus_llm (guess).
* ``apply_authoritative`` — get-or-create an ``fda``-source catalyst with day
  precision, 0.98 confidence and a point window, keyed by a stable
  ``fda:{type}:{company}:{asset}`` dedup_key so re-syncs upsert (and date moves
  get the same ≥14-day slip tracking the landscape sync applies).
* ``supersede_lower_rank`` — the precedence pass: when an authoritative row
  lands, same-subject catalysts from lower-rank sources within ±120 days get
  ``superseded_by`` pointed at it. Rows are never deleted (provenance/history);
  the list API just hides them by default.

Callers: ``workers.regulatory_tasks.sync_fda_adcomm`` (weekly beat + admin
endpoint) and ``POST /catalysts/authoritative`` (analyst-curated PDUFA entry —
no free authoritative PDUFA feed exists, so disclosed dates are keyed in).
"""
from __future__ import annotations

import logging
import re
from datetime import date, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.catalyst_windows import lifecycle_status
from app.entities import load_alias_map, normalize
from app.models.intelligence import Catalyst
from app.models.user import AliasEntityType

logger = logging.getLogger(__name__)

# Higher rank wins. An authoritative agency date overrides the CT.gov registry
# estimate, which overrides an LLM guess from news — never the other way round.
SOURCE_RANK = {"fda": 3, "ct_gov": 2, "corpus_llm": 1, "corporate_pr": 1}

# How far an authoritative date reaches when superseding lower-rank rows: a
# corpus guess of "Q3 2026" for the same decision can sit a quarter away from
# the confirmed day, so the match window is generous but bounded.
PRECEDENCE_WINDOW_DAYS = 120

# Same slip threshold as the landscape sync (S011 P033) — a confirmed date
# moving ≥ this many days later is a real postponement, not record noise.
_SLIP_DAYS = 14


def _norm(text: str | None) -> str:
    """Lowercase + collapse punctuation/whitespace — dedup-key & match identity."""
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9 /-]", "", (text or "").lower())).strip()


def _same_subject(a: Catalyst, b: Catalyst) -> bool:
    """Do two catalysts describe the same asset/company subject?

    Asset is the stronger key: when both rows name one, they must agree (an FDA
    PDUFA for asset A must not eat a guess about asset B at the same sponsor).
    Only when assets can't be compared does the company name decide.
    """
    asset_a, asset_b = _norm(a.asset), _norm(b.asset)
    if asset_a and asset_b:
        return asset_a == asset_b
    company_a, company_b = _norm(a.company), _norm(b.company)
    return bool(company_a) and company_a == company_b


def supersede_lower_rank(
    db: Session, cat: Catalyst, *, window_days: int = PRECEDENCE_WINDOW_DAYS
) -> int:
    """Mark same-subject catalysts from lower-rank sources as superseded by ``cat``.

    Candidates: same ``catalyst_type``, source ranked strictly below ``cat``'s,
    not already superseded, event_date within ±``window_days``. Subject match
    (asset, else company) happens in Python on normalized strings. Returns the
    number of rows newly superseded. Flushes via the caller's commit.
    """
    rank = SOURCE_RANK.get(cat.source or "", 0)
    lower_sources = [s for s, r in SOURCE_RANK.items() if r < rank]
    if not lower_sources or cat.id is None:
        return 0
    candidates = db.execute(
        select(Catalyst).where(
            Catalyst.id != cat.id,
            Catalyst.catalyst_type == cat.catalyst_type,
            Catalyst.source.in_(lower_sources),
            Catalyst.superseded_by.is_(None),
            Catalyst.event_date >= cat.event_date - timedelta(days=window_days),
            Catalyst.event_date <= cat.event_date + timedelta(days=window_days),
        )
    ).scalars().all()
    superseded = 0
    for cand in candidates:
        if _same_subject(cat, cand):
            cand.superseded_by = cat.id
            superseded += 1
    if superseded:
        logger.info(
            "precedence: %s '%s' (%s) superseded %d lower-rank catalyst(s)",
            cat.catalyst_type, cat.title[:60], cat.event_date, superseded,
        )
    return superseded


def apply_authoritative(
    db: Session,
    *,
    catalyst_type: str,
    company: str,
    asset: str | None = None,
    event_date: date,
    title: str,
    url: str | None = None,
    indication: str | None = None,
) -> Catalyst:
    """Upsert a confirmed FDA-sourced catalyst, then run the precedence pass.

    Identity is ``fda:{catalyst_type}:{norm(company)}:{norm(asset or '')}`` —
    one authoritative row per (type, company, asset) subject, so a re-synced
    AdComm or a re-keyed PDUFA updates in place. Confirmed day precision,
    confidence 0.98, point window ``event_date..event_date``; a date moving
    ≥14 days later flips the row to ``slipped`` with the previous date kept
    (same lifecycle rules as the CT.gov sync). Commits before returning.

    The company string is canonicalized through the entity-alias map first so
    "Madrigal Pharmaceuticals, Inc." keys/matches the same as the corpus rows.
    """
    company = normalize((company or "").strip(), AliasEntityType.company, load_alias_map(db))
    asset = (asset or "").strip() or None
    # dedup_key is VARCHAR(256); normalized names keep it short in practice,
    # but a pathological committee/company title must not overflow the column.
    dedup_key = f"fda:{catalyst_type}:{_norm(company)}:{_norm(asset)}"[:256]
    today = date.today()

    existing = db.execute(
        select(Catalyst).where(Catalyst.dedup_key == dedup_key)
    ).scalar_one_or_none()

    values = {
        "event_date": event_date,
        "date_precision": "day",  # confirmed agency dates are real days
        "window_start": event_date,
        "window_end": event_date,
        "catalyst_type": catalyst_type,
        "title": (title or "").strip()[:2000],
        "company": company[:512] or None,
        "asset": (asset or "")[:512] or None,
        "indication": (indication or "").strip().upper()[:32] or None,
        "nct_id": None,
        "url": (url or "").strip()[:1024] or None,
        "source": "fda",
        "confidence": 0.98,
        "dedup_key": dedup_key,
    }

    if existing is None:
        cat = Catalyst(**values)
        cat.status = lifecycle_status(today, event_date, "scheduled")
        db.add(cat)
        db.flush()  # need cat.id for superseded_by
    else:
        cat = existing
        old_date = cat.event_date
        # Slip tracking only applies to a *pending* event moving. Once a row
        # has occurred, a new later date is the subject's next event (an
        # AdComm committee meets repeatedly under one dedup_key) — update in
        # place, don't brand it a slip.
        pending = (cat.status or "scheduled") in ("scheduled", "slipped")
        if pending and old_date and event_date != old_date:
            delta_days = (event_date - old_date).days
            if delta_days >= _SLIP_DAYS:
                cat.status = "slipped"
                cat.prev_event_date = old_date
            elif delta_days <= -_SLIP_DAYS:
                cat.prev_event_date = old_date
        for k, v in values.items():
            if k != "dedup_key":
                setattr(cat, k, v)
        cat.status = lifecycle_status(today, event_date, cat.status or "scheduled")

    supersede_lower_rank(db, cat)
    db.commit()
    return cat

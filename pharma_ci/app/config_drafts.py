"""Onboarding draft store + promotion (P5-B5) — generate → review → approve → live, no auto-publish.

The Wizard's generators write drafts here (``add_draft``); the review surface lists them
(``list_drafts``); approving promotes a draft to its LIVE config table by kind (``approve_draft``);
rejecting discards it (``reject_draft``). Nothing reaches a live feed until approval — the safety gate
between AI/data generation and production config.

Promotion is per-kind. ``competition_groups`` (the B1 sponsor-data output) is implemented: its payload
``[{group_no,name,members[]}]`` is written to ``feed_competition_groups`` (upsert by (feed_key,
group_no)). Other kinds (keyword_rules / views / filter_config / ct_gov_query) raise
``UnsupportedKind`` until their generators (B2-B4) land — promotion mirrors each kind's seed writer.
"""
from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.models.config_draft import ConfigDraft
from app.models.feed_config import FeedCompetitionGroup


class UnsupportedKind(ValueError):
    """Raised when a draft kind has no promotion path yet."""


def add_draft(db: Session, indication: str, kind: str, payload, *,
              confidence: float | None = None, provenance: str | None = None,
              created_by: str | None = None) -> uuid.UUID:
    """Record a generated config item as a draft; returns its id. Caller commits."""
    draft = ConfigDraft(indication_key=indication, kind=kind, payload=payload,
                        confidence=confidence, provenance=provenance, created_by=created_by)
    db.add(draft)
    db.flush()
    return draft.id


def list_drafts(db: Session, indication: str, status: str | None = None) -> list[ConfigDraft]:
    """All drafts for an indication (optionally filtered by status), newest first."""
    q = select(ConfigDraft).where(ConfigDraft.indication_key == indication)
    if status is not None:
        q = q.where(ConfigDraft.status == status)
    return list(db.execute(q.order_by(ConfigDraft.created_at.desc())).scalars().all())


def _promote_competition_groups(db: Session, indication: str, payload) -> int:
    """Write a competition_groups draft payload to feed_competition_groups (upsert by group_no)."""
    groups = payload if isinstance(payload, list) else (payload or {}).get("groups", [])
    n = 0
    for g in groups:
        gno = g.get("group_no")
        if gno is None:
            continue
        db.execute(
            pg_insert(FeedCompetitionGroup)
            .values(feed_key=indication, group_no=gno, name=g.get("name"),
                    companies=list(g.get("members") or []))
            .on_conflict_do_update(
                index_elements=["feed_key", "group_no"],
                set_={"name": g.get("name"), "companies": list(g.get("members") or [])},
            )
        )
        n += 1
    return n


_PROMOTERS = {
    "competition_groups": _promote_competition_groups,
}


def approve_draft(db: Session, draft_id) -> dict:
    """Promote a draft to its live table + mark it approved. Caller commits. Raises ValueError if the
    draft is missing / already decided, UnsupportedKind if the kind has no promotion path yet."""
    draft = db.get(ConfigDraft, draft_id)
    if draft is None:
        raise ValueError(f"no config_draft {draft_id!r}")
    if draft.status != "draft":
        raise ValueError(f"draft {draft_id} already {draft.status}")
    promoter = _PROMOTERS.get(draft.kind)
    if promoter is None:
        raise UnsupportedKind(f"no promotion path for kind {draft.kind!r}")
    promoted = promoter(db, draft.indication_key, draft.payload)
    draft.status = "approved"
    return {"id": str(draft_id), "kind": draft.kind, "promoted": promoted, "status": "approved"}


def reject_draft(db: Session, draft_id) -> dict:
    """Discard a draft (status → rejected); nothing is promoted. Caller commits."""
    draft = db.get(ConfigDraft, draft_id)
    if draft is None:
        raise ValueError(f"no config_draft {draft_id!r}")
    draft.status = "rejected"
    return {"id": str(draft_id), "status": "rejected"}

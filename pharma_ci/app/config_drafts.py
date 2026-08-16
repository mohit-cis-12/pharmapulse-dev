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

from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.models.config_draft import ConfigDraft
from app.models.feed_config import FeedCompetitionGroup, KeywordRule
from app.models.feed_filter import FeedFilterConfig
from app.models.feed_view import FeedView
from app.models.therapy_area import TherapyArea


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


def _promote_ct_gov_query(db: Session, indication: str, payload) -> int:
    """ct_gov_query draft → therapy_areas.ct_gov_query."""
    query = payload.get("query") if isinstance(payload, dict) else payload
    if not query:
        return 0
    db.execute(update(TherapyArea).where(TherapyArea.key == indication).values(ct_gov_query=query))
    return 1


def _promote_filter_config(db: Session, indication: str, payload) -> int:
    """filter_config draft → feed_filter_configs (upsert by feed_key)."""
    p = payload or {}
    cols = {
        "include_keywords": list(p.get("include_keywords") or []),
        "exclude_keywords": list(p.get("exclude_keywords") or []),
        "blocked_publishers": list(p.get("blocked_publishers") or []),
        "recency_hours": p.get("recency_hours"),
        "ai_relevance_enabled": bool(p.get("ai_relevance_enabled", True)),
    }
    cols = {k: v for k, v in cols.items() if v is not None}
    db.execute(
        pg_insert(FeedFilterConfig).values(feed_key=indication, **cols)
        .on_conflict_do_update(index_elements=["feed_key"], set_=cols)
    )
    return 1


def _promote_keyword_rules(db: Session, indication: str, payload) -> int:
    """keyword_rules draft → keyword_rules rows (insert; a fresh onboarding feed has none)."""
    rules = payload if isinstance(payload, list) else (payload or {}).get("keyword_rules", [])
    n = 0
    for i, r in enumerate(rules):
        db.add(KeywordRule(feed_key=indication, tab=r.get("tab", "asset"), terms=r.get("terms") or {},
                           priority=r.get("priority", "medium"), group_no=r.get("group_no", 1),
                           position=r.get("position", i), slug=r.get("slug"),
                           # Absent means TRUE — a draft written before the column existed must
                           # promote to a rule that still discovers, not one that quietly stopped.
                           discovery_eligible=r.get("discovery_eligible", True)))
        n += 1
    if n:
        # G21 slug-pinning: a rule's slug is a stable per-feed reference (config_resolver merges
        # keyword_rules BY slug). A draft rarely carries one, so pin any NULL slug now — same
        # idempotent {tab}-{position} assignment the seed uses — or this feed fails the invariant.
        db.flush()
        from scripts.seed_keyword_rules import _pin_slugs
        _pin_slugs(db)
    return n


def _promote_views(db: Session, indication: str, payload) -> int:
    """views draft → feed_views rows (insert)."""
    views = payload if isinstance(payload, list) else (payload or {}).get("views", [])
    n = 0
    for i, v in enumerate(views):
        db.add(FeedView(feed_key=indication, name=v.get("name") or f"View {i + 1}",
                        is_default=bool(v.get("is_default")), is_system=bool(v.get("is_system")),
                        position=v.get("position", i), criteria=v.get("criteria") or {}))
        n += 1
    return n


def _promote_synonyms(db: Session, indication: str, payload) -> int:
    """synonyms draft → appended to therapy_areas.keyword_terms (the topical vocabulary that feeds the
    CT.gov query + the filter), deduped case-insensitively, order-preserving."""
    syns = payload if isinstance(payload, list) else (payload or {}).get("synonyms", [])
    syns = [str(s).strip() for s in syns if str(s).strip()]
    if not syns:
        return 0
    row = db.execute(select(TherapyArea).where(TherapyArea.key == indication)).scalar_one_or_none()
    if row is None:
        return 0
    terms = list(row.keyword_terms or [])
    seen = {t.lower() for t in terms}
    added = 0
    for s in syns:
        if s.lower() not in seen:
            terms.append(s)
            seen.add(s.lower())
            added += 1
    db.execute(update(TherapyArea).where(TherapyArea.key == indication).values(keyword_terms=terms))
    return added


_PROMOTERS = {
    "competition_groups": _promote_competition_groups,
    "ct_gov_query": _promote_ct_gov_query,
    "filter_config": _promote_filter_config,
    "keyword_rules": _promote_keyword_rules,
    "views": _promote_views,
    "synonyms": _promote_synonyms,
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

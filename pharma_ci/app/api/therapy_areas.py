"""Therapy-area registry API (Plan.txt B14; scaling P1 Group A).

  GET    /therapy-areas         — list (read-open; paginated/filtered, A4)
  GET    /therapy-areas/{key}   — single fetch (A4; the UI selector needs it)
  POST   /therapy-areas         — add a TA (admin; key-validated A6, created as a draft A8)
  PATCH  /therapy-areas/{key}   — edit / enable-disable / retier (admin; audited A5)
  DELETE /therapy-areas/{key}   — remove an EMPTY DRAFT only (admin; disable-vs-delete A8)
"""
from __future__ import annotations

import json
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import or_, select, text
from sqlalchemy.orm import Session

from app.database import get_db
from app.dependencies import get_current_user, require_admin
from app.entitlements import get_visible_indications, require_indication_visible
from app.indications import bump_registry_version, validate_key
from app.models.therapy_area import TherapyArea
from app.models.user import User
from app.models.user_indication_assignment import UserIndicationAssignment
from app.scope_gateway import scope_query

router = APIRouter(prefix="/therapy-areas", tags=["therapy-areas"])


class TAItem(BaseModel):
    key: str
    label: str
    ct_gov_query: str | None
    enabled: bool
    is_default: bool
    position: int
    # ── scaling columns (A4 surfaces them) ──
    activity_tier: str | None = None
    onboarding_status: str | None = None
    status: str | None = None
    last_synced_at: str | None = None
    keyword_terms: list[str] | None = None
    config_template_key: str | None = None
    ontology_term_id: str | None = None
    parent_key: str | None = None


class TACreate(BaseModel):
    key: str
    label: str | None = None
    ct_gov_query: str | None = None
    enabled: bool = True
    activity_tier: str | None = None
    keyword_terms: list[str] | None = None
    config_template_key: str | None = None
    ontology_term_id: str | None = None
    parent_key: str | None = None


class TAUpdate(BaseModel):
    label: str | None = None
    ct_gov_query: str | None = None
    enabled: bool | None = None
    position: int | None = None
    activity_tier: str | None = None
    onboarding_status: str | None = None
    status: str | None = None
    keyword_terms: list[str] | None = None
    config_template_key: str | None = None
    ontology_term_id: str | None = None
    parent_key: str | None = None


def _item(t: TherapyArea) -> TAItem:
    return TAItem(
        key=t.key, label=t.label, ct_gov_query=t.ct_gov_query,
        enabled=t.enabled, is_default=t.is_default, position=t.position,
        activity_tier=t.activity_tier, onboarding_status=t.onboarding_status,
        status=t.status,
        last_synced_at=t.last_synced_at.isoformat() if t.last_synced_at else None,
        keyword_terms=list(t.keyword_terms) if t.keyword_terms else None,
        config_template_key=t.config_template_key,
        ontology_term_id=str(t.ontology_term_id) if t.ontology_term_id else None,
        parent_key=t.parent_key,
    )


@router.get("", response_model=list[TAItem])
def list_therapy_areas(
    enabled_only: bool = False,
    q: str | None = None,
    tier: str | None = None,
    onboarding_status: str | None = None,
    limit: int = Query(default=100, ge=1, le=1000),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
    _user=Depends(get_current_user),
    visible=Depends(get_visible_indications),
) -> list[TAItem]:
    """Paginated + filtered list (A4) — bounded regardless of registry size.

    Tenant-scoped (mechanism #1): a tenant sees only its granted therapy areas
    (the gateway's TherapyArea rule, key ∈ visible); admin/platform-internal see all.
    Registry MUTATIONS (create/patch/delete/rename/merge) are require_admin = always
    ALL, so they are unaffected."""
    stmt = select(TherapyArea)
    if enabled_only:
        stmt = stmt.where(TherapyArea.enabled.is_(True))
    if q:
        like = f"%{q.strip()}%"
        stmt = stmt.where(or_(TherapyArea.key.ilike(like), TherapyArea.label.ilike(like)))
    if tier:
        stmt = stmt.where(TherapyArea.activity_tier == tier.strip().lower())
    if onboarding_status:
        stmt = stmt.where(TherapyArea.onboarding_status == onboarding_status.strip().lower())
    stmt = scope_query(stmt, "TherapyArea", visible)   # tenant -> key ∈ visible; ALL -> unchanged
    stmt = stmt.order_by(TherapyArea.position.asc(), TherapyArea.key.asc()).limit(limit).offset(offset)
    return [_item(t) for t in db.execute(stmt).scalars()]


def _get(db: Session, key: str) -> TherapyArea:
    t = db.execute(
        select(TherapyArea).where(TherapyArea.key == key.strip().upper())
    ).scalar_one_or_none()
    if t is None:
        raise HTTPException(status_code=404, detail="Therapy area not found.")
    return t


@router.get("/{key}", response_model=TAItem)
def get_therapy_area(
    key: str,
    db: Session = Depends(get_db),
    _user=Depends(get_current_user),
    visible=Depends(get_visible_indications),
) -> TAItem:
    # Tenant scope (mechanism #1): a non-entitled key 404s identically to a missing
    # one (no registry-existence oracle). resolve_indication_key would map an alias,
    # but the canonical key is what's gated; admin/platform-internal see all.
    require_indication_visible(visible, key.strip().upper(), "Therapy area not found.")
    return _item(_get(db, key))


@router.post("", response_model=TAItem, status_code=201)
def create_therapy_area(
    payload: TACreate, db: Session = Depends(get_db), _admin=Depends(require_admin)
) -> TAItem:
    try:
        key = validate_key(payload.key)            # A6: charset/length/reserved-word gate
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if db.execute(select(TherapyArea).where(TherapyArea.key == key)).scalar_one_or_none():
        raise HTTPException(status_code=409, detail=f"Therapy area {key} already exists.")
    n = db.execute(select(TherapyArea)).scalars().all()
    t = TherapyArea(
        key=key,
        label=(payload.label or key).strip(),
        ct_gov_query=(payload.ct_gov_query or None),
        enabled=payload.enabled,
        is_default=False,
        position=len(n),
        # A8: a brand-new TA is a DRAFT (deletable until activated); the wizard activates it.
        onboarding_status="draft",
        activity_tier=(payload.activity_tier or "standard"),
        keyword_terms=payload.keyword_terms,
        config_template_key=payload.config_template_key,
        ontology_term_id=payload.ontology_term_id,
        parent_key=payload.parent_key,
    )
    db.add(t)
    db.commit()
    db.refresh(t)
    from app.audit import record
    record(db, _admin, "therapy_area.create", target=key)
    bump_registry_version()                        # drop stale registry caches fleet-wide (A3)
    return _item(t)


@router.patch("/{key}", response_model=TAItem)
def update_therapy_area(
    key: str, payload: TAUpdate, db: Session = Depends(get_db), _admin=Depends(require_admin)
) -> TAItem:
    t = _get(db, key)
    before_enabled, before_tier = t.enabled, t.activity_tier
    changed: dict[str, object] = {}
    for field in ("label", "ct_gov_query", "enabled", "position", "activity_tier",
                  "onboarding_status", "status", "keyword_terms", "config_template_key",
                  "ontology_term_id", "parent_key"):
        val = getattr(payload, field)
        if val is None:
            continue
        if field == "label":
            val = (val.strip() or t.label)
        if field == "ct_gov_query":
            val = (val or None)
        if getattr(t, field) != val:
            setattr(t, field, val)
            changed[field] = val
    db.commit()
    db.refresh(t)
    # ── A5: audit every mutation, with distinct enable/disable/retier actions ──
    from app.audit import record
    if "enabled" in changed and t.enabled != before_enabled:
        record(db, _admin, "therapy_area.enable" if t.enabled else "therapy_area.disable", target=t.key)
    if "activity_tier" in changed and t.activity_tier != before_tier:
        record(db, _admin, "therapy_area.retier", target=t.key,
               detail=json.dumps({"from": before_tier, "to": t.activity_tier}))
    other = {k: v for k, v in changed.items() if k not in ("enabled", "activity_tier")}
    if other:
        record(db, _admin, "therapy_area.update", target=t.key,
               detail=json.dumps({k: (v if isinstance(v, (str, int, bool)) else str(v)) for k, v in other.items()}))
    bump_registry_version()                        # A3
    return _item(t)


def _dependent_row_count(db: Session, key: str) -> int:
    """How many corpus rows are keyed on this indication (across the membership planes)."""
    return int(db.execute(text(
        "SELECT "
        "  (SELECT count(*) FROM landscape_trials WHERE indication = :k) "
        "+ (SELECT count(*) FROM article_feeds   WHERE feed_key   = :k) "
        "+ (SELECT count(*) FROM trial_indications WHERE indication = :k)"
    ), {"k": key}).scalar() or 0)


@router.delete("/{key}")
def delete_therapy_area(
    key: str, db: Session = Depends(get_db), _admin=Depends(require_admin)
) -> dict:
    """A8 — hard-delete is reserved for EMPTY DRAFTS. A default, an active/paused TA,
    or any TA with corpus rows can be DISABLED but not deleted (409 'disable instead')
    so historical data is never orphaned."""
    t = _get(db, key)
    if t.is_default:
        raise HTTPException(status_code=422, detail="Default therapy areas can be disabled but not deleted.")
    if (t.onboarding_status or "active") != "draft":
        raise HTTPException(
            status_code=409,
            detail="Only draft therapy areas can be deleted; disable this one instead (it is active/onboarded).",
        )
    deps = _dependent_row_count(db, t.key)
    if deps > 0:
        raise HTTPException(
            status_code=409,
            detail=f"Therapy area {t.key} has {deps} dependent corpus row(s); disable it instead of deleting.",
        )
    db.delete(t)
    db.commit()
    from app.audit import record
    record(db, _admin, "therapy_area.delete", target=t.key)
    bump_registry_version()                        # A3
    return {"ok": True}


@router.delete("/{key}/purge")
def purge_therapy_area(
    key: str, confirm: str = Query(...), db: Session = Depends(get_db), admin=Depends(require_admin)
) -> dict:
    """DESTRUCTIVE — delete the indication AND ALL of its data: every membership plane, config table,
    trial/landscape/catalyst/signal/article row, recipients and history keyed on it. Unlike the safe
    DELETE (drafts only, refuses if data exists), this purges a LIVE feed completely. Irreversible.
    Requires ``?confirm=<KEY>`` (must equal the indication key); defaults cannot be purged.

    Dependent tables are discovered from the schema (every table with an ``indication`` / ``feed_key``
    column), so a newly-added feed-keyed table is purged automatically."""
    t = _get(db, key)
    if (confirm or "").strip().upper() != t.key.upper():
        raise HTTPException(status_code=422, detail="confirm must equal the indication key to purge.")
    if t.is_default:
        raise HTTPException(status_code=422, detail="Default therapy areas cannot be purged.")
    cols = db.execute(text(
        "SELECT table_name, column_name FROM information_schema.columns "
        "WHERE column_name IN ('indication', 'feed_key') AND table_schema = 'public'"
    )).all()
    purged: dict[str, int] = {}
    for tbl, col in cols:
        res = db.execute(text(f'DELETE FROM "{tbl}" WHERE {col} = :k'), {"k": t.key})
        if res.rowcount:
            purged[tbl] = res.rowcount
    db.execute(text("DELETE FROM therapy_area_aliases WHERE therapy_area_id = :id"), {"id": str(t.id)})
    db.delete(t)
    db.commit()
    from app.audit import record
    record(db, admin, "therapy_area.purge", target=t.key, detail=json.dumps(purged))
    bump_registry_version()
    return {"ok": True, "purged": purged, "total": sum(purged.values())}


# ─────────────────────── A7' — non-destructive rename / merge ───────────────────────
# The key is the immutable join token across the whole corpus, so rename/merge are
# METADATA ops (alias insert + label flip), NEVER an UPDATE-key + corpus re-stamp
# (G4 / supersedes the original P1-A7). Read paths resolve any historical key to the
# current one via app.indications.resolve_indication_key over therapy_area_aliases.

class RenameRequest(BaseModel):
    new_key: str


class MergeRequest(BaseModel):
    into: str   # the surviving destination key


def _upsert_alias(db: Session, ta_id, alias_key: str, kind: str) -> None:
    db.execute(text(
        "INSERT INTO therapy_area_aliases (alias_key, therapy_area_id, kind) "
        "VALUES (:ak, :tid, :kind) "
        "ON CONFLICT (alias_key) DO UPDATE SET therapy_area_id = EXCLUDED.therapy_area_id, kind = EXCLUDED.kind"
    ), {"ak": alias_key, "tid": str(ta_id), "kind": kind})


@router.post("/{key}/rename", response_model=TAItem)
def rename_therapy_area(
    key: str, payload: RenameRequest, db: Session = Depends(get_db), _admin=Depends(require_admin)
) -> TAItem:
    """Rename = record the old key as an alias of THIS TA, then flip the key (one row).
    Zero corpus rewrite; content tagged with the old key still resolves here."""
    t = _get(db, key)
    try:
        new_key = validate_key(payload.new_key)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if new_key == t.key:
        return _item(t)
    if db.execute(select(TherapyArea).where(TherapyArea.key == new_key)).scalar_one_or_none():
        raise HTTPException(status_code=409, detail=f"Therapy area {new_key} already exists; use merge instead.")
    old_key = t.key
    _upsert_alias(db, t.id, old_key, "rename")     # the old key now resolves to this TA
    t.key = new_key                                # flip the slug — single row, NO corpus rewrite
    db.commit()
    db.refresh(t)
    from app.audit import record
    record(db, _admin, "therapy_area.rename", target=new_key,
           detail=json.dumps({"from": old_key, "to": new_key}))
    bump_registry_version()
    return _item(t)


@router.post("/{key}/merge", response_model=TAItem)
def merge_therapy_area(
    key: str, payload: MergeRequest, db: Session = Depends(get_db), _admin=Depends(require_admin)
) -> TAItem:
    """Merge src INTO dst: point src's key + all of src's existing aliases at dst, then
    disable-not-delete src. Both histories resolve to dst; nothing is rewritten."""
    src = _get(db, key)
    dst = _get(db, payload.into)
    if src.id == dst.id:
        raise HTTPException(status_code=422, detail="Cannot merge a therapy area into itself.")
    _upsert_alias(db, dst.id, src.key, "merge")    # src's key now resolves to dst
    db.execute(text("UPDATE therapy_area_aliases SET therapy_area_id = :dst WHERE therapy_area_id = :src"),
               {"dst": str(dst.id), "src": str(src.id)})   # src's prior aliases follow to dst
    src.enabled = False                            # disable-not-delete: history preserved, resolves to dst
    src.status = "deprecated"
    src.deprecated_at = datetime.now(timezone.utc)
    db.commit()
    from app.audit import record
    record(db, _admin, "therapy_area.merge", target=dst.key,
           detail=json.dumps({"src": src.key, "dst": dst.key}))
    bump_registry_version()
    return _item(dst)


# ── Alert recipients (P3-C1) — which users receive this indication's alerts. Populates
# user_indication_assignment (role='recipient'); read by the RECIPIENTS_FROM_ASSIGNMENTS union. ─────────
class RecipientItem(BaseModel):
    user_id: str
    email: str
    channel: str | None   # to | bcc (delivery) ; null = access-only


class RecipientAdd(BaseModel):
    email: str
    channel: str = "to"


@router.get("/{key}/recipients", response_model=list[RecipientItem])
def list_indication_recipients(
    key: str, db: Session = Depends(get_db), _admin=Depends(require_admin)
) -> list[RecipientItem]:
    """The users assigned to receive this indication's alerts."""
    _get(db, key)
    rows = db.execute(
        select(User.id, User.email, UserIndicationAssignment.channel)
        .join(UserIndicationAssignment, UserIndicationAssignment.user_id == User.id)
        .where(UserIndicationAssignment.indication == key.upper(),
               UserIndicationAssignment.role == "recipient")
        .order_by(User.email)
    ).all()
    return [RecipientItem(user_id=str(uid), email=em, channel=ch) for uid, em, ch in rows]


@router.post("/{key}/recipients", response_model=RecipientItem, status_code=201)
def add_indication_recipient(
    key: str, payload: RecipientAdd, db: Session = Depends(get_db), admin=Depends(require_admin)
) -> RecipientItem:
    """Assign a (team) user as a recipient of this indication's alerts. Idempotent on (user, indication)."""
    _get(db, key)
    user = db.execute(
        select(User).where(User.email == payload.email.strip().lower())
    ).scalar_one_or_none()
    if user is None:
        raise HTTPException(status_code=404, detail=f"No user with email {payload.email!r}.")
    channel = payload.channel if payload.channel in ("to", "bcc") else "to"
    existing = db.execute(select(UserIndicationAssignment).where(
        UserIndicationAssignment.user_id == user.id,
        UserIndicationAssignment.indication == key.upper(),
        UserIndicationAssignment.role == "recipient")).scalar_one_or_none()
    if existing is not None:
        existing.channel = channel
    else:
        db.add(UserIndicationAssignment(user_id=user.id, indication=key.upper(),
                                        role="recipient", channel=channel))
    db.commit()
    from app.audit import record
    record(db, admin, "indication.recipient.add", target=key, detail=f"{payload.email} ({channel})")
    return RecipientItem(user_id=str(user.id), email=user.email, channel=channel)


@router.delete("/{key}/recipients/{user_id}")
def remove_indication_recipient(
    key: str, user_id: str, db: Session = Depends(get_db), admin=Depends(require_admin)
) -> dict:
    """Unassign a user from this indication's alert recipients."""
    db.execute(text(
        "DELETE FROM user_indication_assignment "
        "WHERE user_id = :u AND indication = :k AND role = 'recipient'"),
        {"u": user_id, "k": key.upper()})
    db.commit()
    from app.audit import record
    record(db, admin, "indication.recipient.remove", target=key, detail=str(user_id))
    return {"ok": True}

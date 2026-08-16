"""Feed views (saved lenses) + the muted shelf — the Coverage console's backend.

A view is a named tick-criteria doc over one feed (shared, v1). The muted shelf
is a non-destructive, audited list of suppressions. Read endpoints are open (like
the rest of /feed); mutations capture the acting user for the audit trail.
"""
from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import get_db
from app.dependencies import get_current_user, require_section
from app.entitlements import require_entitled_feed_path
from app.indications import is_valid_feed
from app.event_taxonomy import offerable_event_types
from app.models.feed_view import FeedMute, FeedView
from app.models.user import User

# Router-level auth: the write routes here are permission-gated, but the GET
# reads were left open — same forgotten-auth gap as /sources. With the backend on
# a public tunnel and no global auth middleware, that exposed feed config, keyword
# rules, filters, trial-change data and recipient emails to anyone. Every one of
# these is called by the authed frontend (request() sends the bearer), and the
# sibling /trials/{nct} page already requires auth, so gating the whole router is
# correct and non-breaking.
# Router-level feed entitlement -- see feed_config.py for the rationale. Matters more here
# than elsewhere: FeedView/FeedMute are SHARED per feed and are read back by feed.py, so an
# unscoped write changes what every other user sees.
router = APIRouter(
    prefix="/feed",
    tags=["feed-views"],
    dependencies=[Depends(require_section("news")), Depends(get_current_user), Depends(require_entitled_feed_path("indication"))],
)


# ----------------------------- schemas -------------------------------------
class ViewOut(BaseModel):
    id: uuid.UUID
    feed_key: str
    name: str
    is_default: bool
    is_system: bool
    position: int
    criteria: dict


class ViewCreate(BaseModel):
    name: str
    criteria: dict = {}
    is_default: bool = False


class ViewUpdate(BaseModel):
    name: str | None = None
    criteria: dict | None = None
    is_default: bool | None = None


class MuteOut(BaseModel):
    id: uuid.UUID
    feed_key: str
    target_kind: str
    target_value: str
    reason: str | None = None
    created_by: str | None = None


class MuteCreate(BaseModel):
    target_kind: str  # article | source | event_type | entity
    target_value: str
    reason: str | None = None


def _key(db: Session, indication: str) -> str:
    """Validate a feed key against the live registry (P1-C3)."""
    k = indication.upper()
    if not is_valid_feed(db, k):
        raise HTTPException(status_code=404, detail=f"Unknown feed: {indication}")
    return k


# ------------------------------ views --------------------------------------
def _seed_system_views(db: Session, feed_key: str) -> None:
    """Create the system preset lenses for a feed that has none.

    The presets are imported from `scripts.seed_feed_views` rather than restated, so the seeder
    and this fallback can never drift into producing different lenses for feeds onboarded before
    and after container start — which is exactly the class of divergence that made this necessary.

    Best-effort: a feed with no views is a degraded feed, but failing the whole list endpoint over
    it would be worse than returning what is there.
    """
    try:
        from scripts.seed_feed_views import PRESETS
    except Exception:  # noqa: BLE001 — scripts/ is not importable in every context
        return
    try:
        for preset in PRESETS:
            db.add(FeedView(
                feed_key=feed_key,
                name=preset["name"],
                criteria=preset["criteria"],
                is_default=bool(preset.get("is_default")),
                position=int(preset.get("position") or 0),
                is_system=True,
            ))
        db.commit()
    except Exception:  # noqa: BLE001
        db.rollback()


@router.get("/{indication}/views", response_model=list[ViewOut])
def list_views(indication: str, db: Session = Depends(get_db)) -> list[ViewOut]:
    key = _key(db, indication)
    rows = db.execute(
        select(FeedView)
        .where(FeedView.feed_key == key)
        .order_by(FeedView.position.asc(), FeedView.created_at.asc())
    ).scalars().all()
    if not rows:
        # LAZY-CREATE the system presets. `scripts/seed_feed_views.py` builds them at container
        # start, but it runs at docker-compose line 96 — BEFORE `seed_therapy_areas.py` at 113 —
        # and it iterates the registry, so on a fresh database it sees an empty table and falls
        # back to MASH/AUD/ALD. Worse, it never runs again: any feed registered AFTER boot, which
        # is every feed the onboarding wizard creates, gets ZERO views and this endpoint returned
        # an empty list forever. The feed then renders with no lens at all.
        #
        # Reordering the init chain fixes the fresh-database case but cannot fix the post-boot
        # one, so the durable answer belongs here, at the read. Idempotent by construction: it
        # only fires when the feed genuinely has none.
        _seed_system_views(db, key)
        rows = db.execute(
            select(FeedView)
            .where(FeedView.feed_key == key)
            .order_by(FeedView.position.asc(), FeedView.created_at.asc())
        ).scalars().all()
    return [ViewOut(**_view_dict(v)) for v in rows]


@router.post("/{indication}/views", response_model=ViewOut)
def create_view(
    indication: str,
    body: ViewCreate,
    db: Session = Depends(get_db),
    _user: User = Depends(get_current_user),
) -> ViewOut:
    key = _key(db, indication)
    if body.is_default:
        _clear_default(db, key)
    maxpos = db.execute(
        select(FeedView.position)
        .where(FeedView.feed_key == key)
        .order_by(FeedView.position.desc())
    ).scalars().first()
    v = FeedView(
        feed_key=key,
        name=body.name.strip() or "Untitled view",
        criteria=body.criteria or {},
        is_default=body.is_default,
        is_system=False,
        position=(maxpos or 0) + 1,
    )
    db.add(v)
    db.commit()
    db.refresh(v)
    return ViewOut(**_view_dict(v))


@router.put("/{indication}/views/{view_id}", response_model=ViewOut)
def update_view(
    indication: str,
    view_id: uuid.UUID,
    body: ViewUpdate,
    db: Session = Depends(get_db),
    _user: User = Depends(get_current_user),
) -> ViewOut:
    key = _key(db, indication)
    v = db.get(FeedView, view_id)
    if v is None or v.feed_key != key:
        raise HTTPException(status_code=404, detail="View not found")
    if body.name is not None:
        v.name = body.name.strip() or v.name
    if body.criteria is not None:
        v.criteria = body.criteria
    if body.is_default is not None and body.is_default and not v.is_default:
        _clear_default(db, key)
        v.is_default = True
    db.commit()
    db.refresh(v)
    return ViewOut(**_view_dict(v))


@router.delete("/{indication}/views/{view_id}")
def delete_view(
    indication: str,
    view_id: uuid.UUID,
    db: Session = Depends(get_db),
    _user: User = Depends(get_current_user),
) -> dict:
    key = _key(db, indication)
    v = db.get(FeedView, view_id)
    if v is None or v.feed_key != key:
        raise HTTPException(status_code=404, detail="View not found")
    if v.is_system:
        raise HTTPException(status_code=400, detail="System views cannot be deleted")
    db.delete(v)
    db.commit()
    return {"deleted": str(view_id)}


# ------------------------- criteria options --------------------------------
@router.get("/{indication}/criteria-options")
def criteria_options(indication: str, db: Session = Depends(get_db)) -> dict:
    """Catalogue the toggle options the Coverage console renders."""
    _key(db, indication)
    return {
        "content_types": [
            {"value": "news", "label": "News / press"},
            {"value": "trial_update", "label": "Clinical-trial updates"},
            {"value": "filing", "label": "Regulatory filings"},
            {"value": "conference", "label": "Conference / IR"},
        ],
        # Producer-derived, NOT EVENT_WEIGHT.keys(). EVENT_WEIGHT is a weight table with 29 keys;
        # article enrichment emits 9 of them and the live lane 6. Measured on staging across 7,611
        # enriched articles, 18 of the 29 offered here had NEVER appeared — so every view built on
        # one of them matched nothing, silently and forever.
        "event_types": offerable_event_types(),
        "source_tiers": [
            {"value": 1, "label": "Tier 1 — primary"},
            {"value": 2, "label": "Tier 2 — trade press"},
            {"value": 3, "label": "Tier 3 — aggregator"},
        ],
        "priorities": ["high", "medium", "low"],
    }


# ------------------------------ mutes --------------------------------------
@router.get("/{indication}/muted", response_model=list[MuteOut])
def list_mutes(indication: str, db: Session = Depends(get_db)) -> list[MuteOut]:
    key = _key(db, indication)
    rows = db.execute(
        select(FeedMute)
        .where(FeedMute.feed_key == key)
        .order_by(FeedMute.created_at.desc())
    ).scalars().all()
    return [
        MuteOut(
            id=m.id, feed_key=m.feed_key, target_kind=m.target_kind,
            target_value=m.target_value, reason=m.reason, created_by=m.created_by,
        )
        for m in rows
    ]


@router.post("/{indication}/mute", response_model=MuteOut)
def create_mute(
    indication: str,
    body: MuteCreate,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> MuteOut:
    key = _key(db, indication)
    if body.target_kind not in {"article", "source", "event_type", "entity"}:
        raise HTTPException(status_code=400, detail="Bad target_kind")
    m = FeedMute(
        feed_key=key,
        target_kind=body.target_kind,
        target_value=body.target_value,
        reason=body.reason,
        created_by=getattr(user, "email", None),
    )
    db.add(m)
    db.commit()
    db.refresh(m)
    return MuteOut(
        id=m.id, feed_key=m.feed_key, target_kind=m.target_kind,
        target_value=m.target_value, reason=m.reason, created_by=m.created_by,
    )


@router.delete("/{indication}/mute/{mute_id}")
def delete_mute(
    indication: str,
    mute_id: uuid.UUID,
    db: Session = Depends(get_db),
    _user: User = Depends(get_current_user),
) -> dict:
    key = _key(db, indication)
    m = db.get(FeedMute, mute_id)
    if m is None or m.feed_key != key:
        raise HTTPException(status_code=404, detail="Mute not found")
    db.delete(m)
    db.commit()
    return {"unmuted": str(mute_id)}


# ------------------------------ helpers ------------------------------------
def _view_dict(v: FeedView) -> dict:
    return {
        "id": v.id,
        "feed_key": v.feed_key,
        "name": v.name,
        "is_default": v.is_default,
        "is_system": v.is_system,
        "position": v.position,
        "criteria": v.criteria or {},
    }


def _clear_default(db: Session, feed_key: str) -> None:
    for v in db.execute(
        select(FeedView).where(
            FeedView.feed_key == feed_key, FeedView.is_default.is_(True)
        )
    ).scalars().all():
        v.is_default = False

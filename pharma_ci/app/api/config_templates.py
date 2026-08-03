"""Config-as-Template admin API (P3-A7/A8) — manage the disease-class config templates.

  GET    /config-templates                      — list classes (read-open; +feed/child counts)
  GET    /config-templates/{class_key}           — one class (payload + resolved chain) (read-open)
  GET    /config-templates/{class_key}/diff       — A8 inheritance diff vs the parent (read-open)
  GET    /config-templates/effective/{feed_key}   — a feed's resolved effective config (read-open)
  POST   /config-templates                       — create a class (admin)
  PATCH  /config-templates/{class_key}            — update label/parent/payload (admin; bumps version)
  DELETE /config-templates/{class_key}            — delete (admin; refused if any feed/child references it)

The class payload is the inheritable default for every templatable kind; a feed inherits a class via
``therapy_areas.config_template_key`` and stores sparse overrides in ``feed_config_overrides``
(``app/config_resolver.py``). This API never mutates feed overrides — only the class templates.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import config_resolver as R
from app.config_resolver import MERGE_SPEC, _chain, _merged_payload
from app.database import get_db
from app.dependencies import get_current_user, require_admin
from app.entitlements import ALL, get_visible_indications, require_indication_visible
from app.models.config_template import ConfigTemplate
from app.models.therapy_area import TherapyArea
from app.scope_gateway import scope_query

# Router-level auth: the GET routes here had none, and with no global auth
# middleware in app.main that made them anonymously readable over the public
# tunnel. Write routes keep their stricter require_* dependency on top.
router = APIRouter(
    prefix="/config-templates",
    tags=["config-templates"],
    dependencies=[Depends(get_current_user)],
)

_MAX_DEPTH = 8


class TemplateItem(BaseModel):
    class_key: str
    parent_class_key: str | None
    label: str
    version: int
    is_default: bool
    feed_count: int = 0      # feeds (therapy_areas) pointing directly at this class
    child_count: int = 0     # classes whose parent is this class


class TemplateDetail(TemplateItem):
    payload: dict
    chain: list[str]              # the inheritance chain root→leaf
    merged_payload: dict          # the chain folded (what an inheriting feed sees, pre-override)


class TemplateCreate(BaseModel):
    class_key: str
    label: str
    parent_class_key: str | None = None
    payload: dict = {}
    is_default: bool = False


class TemplateUpdate(BaseModel):
    label: str | None = None
    parent_class_key: str | None = None
    payload: dict | None = None
    is_default: bool | None = None


def _counts(db: Session, visible) -> tuple[dict, dict]:
    """Per-class feed and child counts. The feed count is entitlement-scoped, so a
    restricted member sees how many of THEIR feeds sit under a class, not the fleet's."""
    feed_counts = dict(
        db.execute(
            scope_query(
                select(TherapyArea.config_template_key, func.count())
                .where(TherapyArea.config_template_key.isnot(None)),
                "TherapyArea", visible,
            ).group_by(TherapyArea.config_template_key)
        ).all()
    )
    child_counts = dict(
        db.execute(
            select(ConfigTemplate.parent_class_key, func.count())
            .where(ConfigTemplate.parent_class_key.isnot(None))
            .group_by(ConfigTemplate.parent_class_key)
        ).all()
    )
    return feed_counts, child_counts


def _item(t: ConfigTemplate, feed_counts: dict, child_counts: dict) -> TemplateItem:
    return TemplateItem(
        class_key=t.class_key, parent_class_key=t.parent_class_key, label=t.label,
        version=t.version, is_default=t.is_default,
        feed_count=feed_counts.get(t.class_key, 0), child_count=child_counts.get(t.class_key, 0),
    )


@router.get("", response_model=list[TemplateItem])
def list_templates(
    db: Session = Depends(get_db),
    visible=Depends(get_visible_indications),
) -> list[TemplateItem]:
    feed_counts, child_counts = _counts(db, visible)
    rows = db.execute(select(ConfigTemplate).order_by(ConfigTemplate.class_key.asc())).scalars().all()
    return [_item(t, feed_counts, child_counts) for t in rows]


@router.get("/effective/{feed_key}")
def effective_config(
    feed_key: str,
    db: Session = Depends(get_db),
    visible=Depends(get_visible_indications),
) -> dict:
    """A feed's resolved effective config (class chain ⊕ its stored overrides), per kind."""
    # The whole resolved config of any feed, by path param -- needs the same gate as
    # the rest of the per-feed config surface.
    require_indication_visible(visible, feed_key.upper(),
                               f"feed {feed_key!r} has no class template")
    resolved = R.resolve_all(db, feed_key)
    if resolved is None:
        raise HTTPException(status_code=404, detail=f"feed {feed_key!r} has no class template")
    return resolved


@router.get("/{class_key}", response_model=TemplateDetail)
def get_template(
    class_key: str,
    db: Session = Depends(get_db),
    visible=Depends(get_visible_indications),
) -> TemplateDetail:
    t = db.get(ConfigTemplate, class_key)
    if t is None:
        raise HTTPException(status_code=404, detail=f"no config template {class_key!r}")
    feed_counts, child_counts = _counts(db, visible)
    base = _item(t, feed_counts, child_counts)
    return TemplateDetail(
        **base.model_dump(),
        payload=t.payload or {},
        chain=[c.class_key for c in _chain(db, class_key)],
        merged_payload=_merged_payload(db, class_key),
    )


@router.get("/{class_key}/diff")
def template_diff(class_key: str, db: Session = Depends(get_db)) -> dict:
    """A8 — what this class contributes ON TOP of its parent: per kind, ``unchanged`` if the merged
    result equals the parent's, else ``{parent, effective}`` so the UI can show the override delta."""
    t = db.get(ConfigTemplate, class_key)
    if t is None:
        raise HTTPException(status_code=404, detail=f"no config template {class_key!r}")
    parent_merged = _merged_payload(db, t.parent_class_key) if t.parent_class_key else {}
    self_merged = _merged_payload(db, class_key)
    out: dict[str, dict] = {}
    for kind in MERGE_SPEC:
        p = parent_merged.get(kind, R._empty(kind))
        e = self_merged.get(kind, R._empty(kind))
        out[kind] = {"changed": p != e, "parent": p, "effective": e}
    return {"class_key": class_key, "parent_class_key": t.parent_class_key, "kinds": out}


@router.post("", response_model=TemplateItem, status_code=201)
def create_template(
    payload: TemplateCreate,
    db: Session = Depends(get_db),
    _admin=Depends(require_admin),
) -> TemplateItem:
    if db.get(ConfigTemplate, payload.class_key) is not None:
        raise HTTPException(status_code=409, detail=f"class {payload.class_key!r} already exists")
    if payload.parent_class_key and db.get(ConfigTemplate, payload.parent_class_key) is None:
        raise HTTPException(status_code=400, detail=f"unknown parent {payload.parent_class_key!r}")
    t = ConfigTemplate(
        class_key=payload.class_key, label=payload.label,
        parent_class_key=payload.parent_class_key, payload=payload.payload or {},
        is_default=payload.is_default,
    )
    db.add(t)
    db.commit()
    feed_counts, child_counts = _counts(db, ALL)  # admin-only write path
    return _item(t, feed_counts, child_counts)


@router.patch("/{class_key}", response_model=TemplateItem)
def update_template(
    class_key: str,
    patch: TemplateUpdate,
    db: Session = Depends(get_db),
    _admin=Depends(require_admin),
) -> TemplateItem:
    t = db.get(ConfigTemplate, class_key)
    if t is None:
        raise HTTPException(status_code=404, detail=f"no config template {class_key!r}")
    if patch.parent_class_key is not None:
        if patch.parent_class_key and db.get(ConfigTemplate, patch.parent_class_key) is None:
            raise HTTPException(status_code=400, detail=f"unknown parent {patch.parent_class_key!r}")
        if _would_cycle(db, class_key, patch.parent_class_key or None):
            raise HTTPException(status_code=400, detail="parent change would create a cycle")
        t.parent_class_key = patch.parent_class_key or None
    if patch.label is not None:
        t.label = patch.label
    if patch.is_default is not None:
        t.is_default = patch.is_default
    if patch.payload is not None:
        t.payload = patch.payload
    t.version = (t.version or 1) + 1  # P3-A5: bump so inheriting reads see the new revision
    db.commit()
    feed_counts, child_counts = _counts(db, ALL)  # admin-only write path
    return _item(t, feed_counts, child_counts)


@router.delete("/{class_key}")
def delete_template(
    class_key: str,
    db: Session = Depends(get_db),
    _admin=Depends(require_admin),
) -> dict:
    t = db.get(ConfigTemplate, class_key)
    if t is None:
        raise HTTPException(status_code=404, detail=f"no config template {class_key!r}")
    feed_counts, child_counts = _counts(db, ALL)  # admin-only write path
    if feed_counts.get(class_key) or child_counts.get(class_key):
        raise HTTPException(
            status_code=409,
            detail=f"class {class_key!r} is referenced by "
                   f"{feed_counts.get(class_key, 0)} feed(s) / {child_counts.get(class_key, 0)} child class(es)",
        )
    db.delete(t)
    db.commit()
    return {"deleted": class_key}


def _would_cycle(db: Session, class_key: str, new_parent: str | None) -> bool:
    """True if setting ``class_key``'s parent to ``new_parent`` would form a cycle."""
    seen, cur, depth = {class_key}, new_parent, 0
    while cur and depth < _MAX_DEPTH:
        if cur in seen:
            return True
        seen.add(cur)
        nxt = db.get(ConfigTemplate, cur)
        cur = nxt.parent_class_key if nxt else None
        depth += 1
    return False

"""Config-as-Template resolver (P3-A2/A3/A4) — ``effective = template ⊕ overrides``.

The single chokepoint every config consumer reads through so it never needs to know whether a value
came from a class template or a per-feed override. Three layers:

* **A3 inheritance chain** — ``_chain`` walks ``parent_class_key`` root→leaf (cycle-guarded, depth ≤
  ``_MAX_DEPTH``); ``_merged_payload`` folds the chain so a child class overrides its parent, applying
  the A4 merge rules at each fold step (a child payload is a DELTA on its parent).
* **A4 merge spec** — ``MERGE_SPEC`` declares, per object kind, HOW a delta combines with a base:
  list-by-slug (keyword_rules) / list-by-name (views) with ``__deleted__`` tombstones; set-by-key
  add/remove (alert_criteria); map-by-group add/remove members (competition_groups); whole-doc
  replace-on-present (alert_filter); per-field scalar-replace / list add-remove (filter_config).
  Override ALWAYS wins on its key; silent-append is never used.
* **A2 resolve** — ``resolve(db, feed_key, kind)`` loads the feed's ``config_template_key``, builds the
  merged class payload, then applies the feed's override doc. The per-feed override STORE
  (``feed_config_overrides``, P3-B1) is auto-loaded when the caller passes no ``overrides`` — so a
  bare ``resolve(db, feed_key, kind)`` returns ``template ⊕ stored-overrides``. A caller that passes
  ``overrides`` explicitly (e.g. a dry-run / a reconciliation preview) bypasses the store and uses
  exactly that doc; pass ``{}`` to force pure class-template effective config.

Read-only over the templates; the caller owns the txn. Returns plain dicts/lists in the SAME shape
today's consumers expect, so wiring a consumer onto ``resolve`` is output-identical (the P3-D3
zero-diff gate) — only the SOURCE moves from raw ``feed_key``-scoped rows to this layer.
"""
from __future__ import annotations

from app import feature_flags

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.config_template import ConfigTemplate

_MAX_DEPTH = 8
_TOMBSTONE = "__deleted__"

# The templatable object kinds + their merge strategy (A4). Order = stable resolve_all order.
MERGE_SPEC: dict[str, str] = {
    "keyword_rules": "list_by_slug",       # list of rule dicts keyed on "slug"
    "views": "list_by_name",               # list of view dicts keyed on "name"
    "alert_criteria": "set_by_cell",        # list of {"topic_slug","group_no"}; delta {add,remove}
    "competition_groups": "map_by_group",   # {group_no: {name, members[]}}; delta {group_no:{name?,add,remove}}
    "alert_filter": "whole_doc",            # {field: [...]}; delta replaces present keys
    "filter_config": "field_merge",          # {field: scalar|list}; delta per-field replace / add-remove
}


def _empty(kind: str):
    return {} if MERGE_SPEC.get(kind) in ("map_by_group", "whole_doc", "field_merge") else []


# ── A4 merge primitives ──────────────────────────────────────────────────────
def _merge_list_by_key(base: list, delta, key: str) -> list:
    """Override replaces/adds by ``key``; an item with ``__deleted__`` removes the inherited one;
    new keys append. Base order preserved. ``delta`` may be a full list (the usual class payload) or
    a sparse delta list (a feed/child override)."""
    out = [dict(x) for x in (base or [])]
    index = {x.get(key): i for i, x in enumerate(out) if x.get(key) is not None}
    for item in (delta or []):
        k = item.get(key)
        if k is None:
            out.append(dict(item))
            continue
        if item.get(_TOMBSTONE):
            if k in index:
                out[index[k]] = None
            continue
        if k in index:
            out[index[k]] = dict(item)
        else:
            index[k] = len(out)
            out.append(dict(item))
    return [x for x in out if x is not None]


def _merge_set_by_cell(base: list, delta) -> list:
    """alert_criteria: a set of ``(topic_slug, group_no)`` checked cells. ``delta`` = a plain list
    (replace) or ``{"add":[cells], "remove":[cells]}`` deltas. Result deduped, order-stable."""
    def _key(c):
        return (c.get("topic_slug"), c.get("group_no"))
    if isinstance(delta, list):                      # full replace
        seen, out = set(), []
        for c in delta:
            if _key(c) not in seen:
                seen.add(_key(c)); out.append(dict(c))
        return out
    cells = {_key(c): dict(c) for c in (base or [])}
    for c in (delta or {}).get("add", []) or []:
        cells[_key(c)] = dict(c)
    for c in (delta or {}).get("remove", []) or []:
        cells.pop(_key(c), None)
    return list(cells.values())


def _merge_map_by_group(base: dict, delta) -> dict:
    """competition_groups: ``{group_no: {name, members[]}}``. A group delta sets ``name`` and
    ``members = base ∪ add − remove`` (order-stable)."""
    out = {str(g): {"name": v.get("name"), "members": list(v.get("members") or [])}
           for g, v in (base or {}).items()}
    for g, d in (delta or {}).items():
        g = str(g)
        cur = out.get(g) or {"name": None, "members": []}
        if "name" in d and d["name"] is not None:
            cur["name"] = d["name"]
        members = list(cur.get("members") or [])
        if "members" in d and d["members"] is not None:        # explicit full replace
            members = list(d["members"])
        for m in d.get("add", []) or []:
            if m not in members:
                members.append(m)
        rm = set(d.get("remove", []) or [])
        members = [m for m in members if m not in rm]
        cur["members"] = members
        out[g] = cur
    return out


def _merge_field(base: dict, delta) -> dict:
    """filter_config: per-field. A scalar (or plain list) replaces; ``{"add":[],"remove":[]}``
    merges a list field (base ∪ add − remove)."""
    out = dict(base or {})
    for field, val in (delta or {}).items():
        if isinstance(val, dict) and ("add" in val or "remove" in val):
            cur = list(out.get(field) or [])
            for m in val.get("add", []) or []:
                if m not in cur:
                    cur.append(m)
            rm = set(val.get("remove", []) or [])
            out[field] = [m for m in cur if m not in rm]
        else:
            out[field] = val
    return out


def _apply(base, delta, kind: str):
    """Apply a delta onto a base for ``kind`` per MERGE_SPEC (A4). Used both for inheritance folding
    (child payload onto parent) and feed-override application."""
    if delta is None:
        return base
    strat = MERGE_SPEC.get(kind)
    if strat == "list_by_slug":
        return _merge_list_by_key(base or [], delta, "slug")
    if strat == "list_by_name":
        return _merge_list_by_key(base or [], delta, "name")
    if strat == "set_by_cell":
        return _merge_set_by_cell(base or [], delta)
    if strat == "map_by_group":
        return _merge_map_by_group(base or {}, delta)
    if strat == "field_merge":
        return _merge_field(base or {}, delta)
    if strat == "whole_doc":                       # replace present keys
        return {**(base or {}), **(delta or {})}
    return delta if delta is not None else base    # unknown kind: last-writer-wins


# ── A3 inheritance chain ──────────────────────────────────────────────────────
def _chain(db: Session, class_key: str) -> list[ConfigTemplate]:
    """The template chain root→leaf for ``class_key`` (cycle-guarded, depth ≤ _MAX_DEPTH).
    Returns ``[]`` if the class doesn't exist."""
    rev: list[ConfigTemplate] = []
    seen: set[str] = set()
    key = class_key
    while key and key not in seen and len(rev) < _MAX_DEPTH:
        seen.add(key)
        tmpl = db.get(ConfigTemplate, key)
        if tmpl is None:
            break
        rev.append(tmpl)
        key = tmpl.parent_class_key
    return list(reversed(rev))   # root first


# P3-A5 merged-payload cache (version-keyed; invalidates automatically when any class in the chain
# bumps its version on write). Process-local; populated only when CONFIG_RESOLVER_CACHE is on.
_MERGED_CACHE: dict = {}
_CACHE_STATS = {"hits": 0, "misses": 0}


def _merged_payload(db: Session, class_key: str) -> dict:
    """Fold the inheritance chain root→leaf so a child class overrides its parent (A3), applying the
    A4 merge rules per kind. Returns the merged class payload ``{kind: value}``.

    P3-A5: when CONFIG_RESOLVER_CACHE is on, the fold is memoized under the chain's
    ``(class_key, version)`` signature — a template write bumps ``version`` so the signature changes
    and the stale entry is bypassed. Cached entries are deep-copied in/out so a consumer mutating a
    resolved value can never corrupt the cache."""
    import copy

    from app.config import settings

    chain = _chain(db, class_key)
    use_cache = feature_flags.flag('config_resolver_cache')
    if use_cache:
        sig = (class_key, tuple((t.class_key, t.version) for t in chain))
        cached = _MERGED_CACHE.get(sig)
        if cached is not None:
            _CACHE_STATS["hits"] += 1
            return copy.deepcopy(cached)
        _CACHE_STATS["misses"] += 1

    acc: dict = {}
    for tmpl in chain:
        payload = tmpl.payload or {}
        for kind in MERGE_SPEC:
            if kind in payload:
                acc[kind] = _apply(acc.get(kind, _empty(kind)), payload[kind], kind)

    if use_cache:
        _MERGED_CACHE[sig] = copy.deepcopy(acc)
    return acc


# ── A2 resolve ────────────────────────────────────────────────────────────────
def _class_key_for(db: Session, feed_key: str) -> str | None:
    from app.models.therapy_area import TherapyArea
    return db.execute(
        select(TherapyArea.config_template_key).where(TherapyArea.key == feed_key)
    ).scalar_one_or_none()


def _overrides_for(db: Session, feed_key: str) -> dict:
    """The feed's stored override doc ``{kind: delta}`` from ``feed_config_overrides`` (P3-B1), or
    ``{}`` when the feed has no override row. Read-only; the caller owns the txn."""
    from app.models.feed_config_override import FeedConfigOverride
    row = db.get(FeedConfigOverride, feed_key)
    return (row.payload or {}) if row is not None else {}


def resolve(db: Session, feed_key: str, kind: str, overrides: dict | None = None):
    """Effective config for one ``kind`` of one feed = its class template chain ⊕ the feed's
    override doc. When ``overrides`` is omitted (``None``) the feed's STORE row
    (``feed_config_overrides``) is auto-loaded; pass ``overrides`` explicitly to bypass the store
    (``{}`` = force pure class-template effective). Returns ``None`` when the feed has no class
    template (the consumer keeps its legacy raw-row path during migration)."""
    if kind not in MERGE_SPEC:
        raise ValueError(f"unknown config kind: {kind!r}")
    class_key = _class_key_for(db, feed_key)
    if not class_key:
        return None
    value = _merged_payload(db, class_key).get(kind, _empty(kind))
    if overrides is None:
        overrides = _overrides_for(db, feed_key)
    if overrides and kind in overrides:
        value = _apply(value, overrides[kind], kind)
    return value


def resolve_all(db: Session, feed_key: str, overrides: dict | None = None) -> dict | None:
    """``{kind: effective}`` for every templatable kind of a feed; ``None`` if it has no class.
    The override STORE is loaded ONCE here (when ``overrides`` is omitted) and threaded to each
    per-kind ``resolve`` so the store is not re-queried per kind."""
    if not _class_key_for(db, feed_key):
        return None
    if overrides is None:
        overrides = _overrides_for(db, feed_key)
    return {kind: resolve(db, feed_key, kind, overrides=overrides) for kind in MERGE_SPEC}

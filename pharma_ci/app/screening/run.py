"""Executor: run a compiled screen — count, sort, paginate, facet (P017-S001).

The result shape is the contract the generic screener grid consumes:
``{entity_type, total, limit, offset, rows, facets}``.
"""
from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.entitlements import ALL
from app.scope_gateway import SCOPE_RULES
from app.screening.compile import ScreenValidationError, compile_filter
from app.screening.model import (
    DEFAULT_SORT,
    ENTITY_MODELS,
    ROW_FIELDS,
    SCHEMAS,
    ScreenRequest,
)


def _json_value(v: Any) -> Any:
    if isinstance(v, (datetime, date)):
        return v.isoformat()
    if isinstance(v, uuid.UUID):
        return str(v)
    return v


def run_screen(db: Session, req: ScreenRequest, visible=ALL) -> dict:
    """Execute one screen and return the grid-ready result set + facet counts.

    Tenant-scoped (mechanism #1): when ``visible`` is a key set (not ALL) the screen's
    entity model is filtered through the gateway's SCOPE_RULES — so a 'trial' screen is
    restricted to entitled indications (LandscapeTrial.indication ∈ visible). An entity
    type with no gateway rule (e.g. 'investigator' → InvestigatorProfile) is not scoped.
    The ALL default preserves today's behavior and the worker/monitor callers. This one
    point scopes every run_screen caller (the /screen + /pql routers and the .xlsx export)."""
    schema = SCHEMAS.get(req.entity_type)
    if schema is None:
        raise ScreenValidationError(
            f"Unknown entity_type {req.entity_type!r} (known: {', '.join(SCHEMAS)})"
        )
    model = ENTITY_MODELS[req.entity_type]
    where = compile_filter(req.entity_type, req.filter)
    conds = [where]
    if visible is not ALL:
        rule = SCOPE_RULES.get(model.__name__)
        if rule is not None:
            conds.append(rule(visible))

    total = db.execute(select(func.count()).select_from(model).where(*conds)).scalar_one()

    # Explicit sort (sortable fields only), then the entity default as a
    # stable tiebreaker so pagination doesn't shuffle equal keys.
    order_by: list[Any] = []
    for s in req.sort:
        spec = schema.get(s.field)
        if spec is None or not spec.sortable:
            raise ScreenValidationError(f"Field {s.field!r} is not sortable")
        col = spec.col()
        order_by.append(col.desc().nullslast() if s.dir == "desc" else col.asc().nullslast())
    order_by.extend(DEFAULT_SORT.get(req.entity_type, []))

    fields = ROW_FIELDS[req.entity_type]
    stmt = (
        select(*[c for _, c in fields])
        .where(*conds)
        .order_by(*order_by)
        .limit(req.limit)
        .offset(req.offset)
    )
    rows = [
        {name: _json_value(v) for (name, _), v in zip(fields, row)}
        for row in db.execute(stmt).all()
    ]

    # Facets: same filter, grouped by the field's column (phase facets on
    # phase_rank, returned as a string rank), top 20 by count, NULLs skipped.
    facets: dict[str, list[dict]] = {}
    for fname in req.facets:
        spec = schema.get(fname)
        if spec is None or not spec.facetable:
            raise ScreenValidationError(f"Field {fname!r} is not facetable")
        col = spec.col()
        fstmt = (
            select(col, func.count())
            .select_from(model)
            .where(*conds, col.isnot(None))
            .group_by(col)
            .order_by(func.count().desc(), col.asc())
            .limit(20)
        )
        facets[fname] = [
            {"value": str(v), "count": int(n)} for v, n in db.execute(fstmt).all()
        ]

    return {
        "entity_type": req.entity_type,
        "total": int(total),
        "limit": req.limit,
        "offset": req.offset,
        "rows": rows,
        "facets": facets,
    }

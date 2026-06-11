"""Compiler: declarative filter model → SQLAlchemy boolean expression (P017-S001).

Every predicate is checked against the entity's schema registry — unknown
fields and disallowed ops raise ``ScreenValidationError`` (no arbitrary column
access), and all values are bound as parameters (no injection).
"""
from __future__ import annotations

from datetime import date
from typing import Any

from sqlalchemy import and_, or_, true

from app.screening.model import SCHEMAS, FieldSpec, FilterGroup, Predicate


class ScreenValidationError(Exception):
    """A screen referenced an unknown field, a disallowed op, or a bad value."""

    def __init__(self, detail: str) -> None:
        super().__init__(detail)
        self.detail = detail


def _coerce(spec: FieldSpec, value: Any) -> Any:
    """Coerce one scalar value to the field's type (dates from ISO, ranks to int)."""
    if spec.type == "date" and isinstance(value, str):
        try:
            return date.fromisoformat(value)
        except ValueError:
            raise ScreenValidationError(
                f"Field {spec.name!r} expects an ISO date (YYYY-MM-DD), got {value!r}"
            )
    if spec.type == "ordinal":
        try:
            return int(value)
        except (TypeError, ValueError):
            raise ScreenValidationError(
                f"Field {spec.name!r} expects an integer rank, got {value!r}"
            )
    return value


def _predicate_expr(spec: FieldSpec, p: Predicate) -> Any:
    col = spec.col()
    if spec.array:
        # Postgres ARRAY membership (e.g. investigator.indications): scalar
        # comparison would be array equality, so eq becomes `value = ANY(col)`
        # and in becomes `col && ARRAY[values]` (overlap) — both parameterized.
        if p.op == "exists":
            return col.isnot(None)
        if p.op == "eq":
            return col.any(_coerce(spec, p.value))
        if p.op == "in":
            if not isinstance(p.value, (list, tuple)) or not p.value:
                raise ScreenValidationError(
                    f"op 'in' on field {spec.name!r} needs a non-empty list value"
                )
            return col.overlap([_coerce(spec, v) for v in p.value])
        raise ScreenValidationError(
            f"op {p.op!r} not supported on array field {spec.name!r}"
        )
    if p.op == "exists":
        return col.isnot(None)
    if p.op == "in":
        if not isinstance(p.value, (list, tuple)) or not p.value:
            raise ScreenValidationError(f"op 'in' on field {spec.name!r} needs a non-empty list value")
        return col.in_([_coerce(spec, v) for v in p.value])
    if p.op == "between":
        if not isinstance(p.value, (list, tuple)) or len(p.value) != 2:
            raise ScreenValidationError(f"op 'between' on field {spec.name!r} needs a [low, high] value")
        lo, hi = (_coerce(spec, v) for v in p.value)
        return and_(col >= lo, col <= hi)
    v = _coerce(spec, p.value)
    if p.op == "eq":
        return col == v
    if p.op == "neq":
        return col != v
    if p.op == "gte":
        return col >= v
    if p.op == "lte":
        return col <= v
    if p.op == "gt":
        return col > v
    if p.op == "lt":
        return col < v
    if p.op == "contains":
        return col.ilike(f"%{v}%")
    raise ScreenValidationError(f"Unsupported op {p.op!r}")  # unreachable: op is Literal-validated


def _compile_group(schema: dict[str, FieldSpec], group: FilterGroup) -> Any:
    parts = []
    for child in group.children:
        if isinstance(child, FilterGroup):
            parts.append(_compile_group(schema, child))
            continue
        spec = schema.get(child.field)
        if spec is None:
            raise ScreenValidationError(
                f"Unknown field {child.field!r} (known: {', '.join(schema)})"
            )
        if child.op not in spec.ops:
            raise ScreenValidationError(
                f"op {child.op!r} not allowed for field {child.field!r} (allowed: {', '.join(spec.ops)})"
            )
        parts.append(_predicate_expr(spec, child))
    if not parts:
        return true()
    return and_(*parts) if group.op == "and" else or_(*parts)


def compile_filter(entity_type: str, group: FilterGroup | None) -> Any:
    """Compile a (possibly None) filter tree to a SQLAlchemy boolean expression."""
    schema = SCHEMAS.get(entity_type)
    if schema is None:
        raise ScreenValidationError(
            f"Unknown entity_type {entity_type!r} (known: {', '.join(SCHEMAS)})"
        )
    if group is None:
        return true()
    return _compile_group(schema, group)

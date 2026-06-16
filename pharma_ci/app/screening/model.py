"""Declarative screening filter model + per-entity schema registry (P017-S001).

One engine powers every screener: a screener is just a filter schema plus the
row columns it returns. Predicates are validated against the schema (so a
request can never touch an arbitrary column) and compiled to parameterized
SQLAlchemy expressions in ``compile.py``. Registered entities: ``trial`` over
``landscape_trials`` (P019-S001) and ``investigator`` over the materialized
``investigator_profiles`` projection (P020-S001, slice 3.4).
"""
from __future__ import annotations

from dataclasses import dataclass
from types import FunctionType
from typing import Any, Literal

from pydantic import BaseModel, Field

from app.models.intelligence import InvestigatorProfile, LandscapeTrial


class Predicate(BaseModel):
    """One typed filter clause: ``field op value``."""

    field: str
    op: Literal["eq", "neq", "gte", "lte", "gt", "lt", "in", "contains", "between", "exists"]
    value: Any = None


class FilterGroup(BaseModel):
    """Nested AND/OR group of predicates and sub-groups."""

    op: Literal["and", "or"]
    children: list[Predicate | FilterGroup]


FilterGroup.model_rebuild()


class SortSpec(BaseModel):
    field: str
    dir: Literal["asc", "desc"] = "asc"


class ScreenRequest(BaseModel):
    """The serializable screen — also the saved-screen payload later (P022)."""

    entity_type: str
    filter: FilterGroup | None = None
    sort: list[SortSpec] = Field(default_factory=list)
    limit: int = Field(default=50, ge=1, le=200)
    offset: int = Field(default=0, ge=0)
    facets: list[str] = Field(default_factory=list)


@dataclass(frozen=True)
class FieldSpec:
    """One filterable field: its type, allowed ops, vocab and backing column.

    ``column`` is a SQLAlchemy ORM attribute, or a zero-arg callable returning
    one (for lazily-resolved/derived columns). ``values is None`` on an enum
    means the vocab is dynamic and resolved at request time (e.g. indication
    from the therapy-area registry). ``array`` marks a Postgres ARRAY column:
    the compiler switches eq/in to membership semantics (``= ANY`` / ``&&``
    overlap) instead of scalar comparison.
    """

    name: str
    label: str
    type: Literal["string", "number", "date", "enum", "ordinal"]
    ops: list[str]
    column: Any
    values: list[str] | None = None
    sortable: bool = False
    facetable: bool = False
    array: bool = False
    default_visible: bool = True

    def col(self) -> Any:
        """The concrete SQLAlchemy column this field filters/sorts/facets on."""
        return self.column() if isinstance(self.column, FunctionType) else self.column


TRIAL_STATUS_VALUES = [
    "RECRUITING",
    "ACTIVE_NOT_RECRUITING",
    "NOT_YET_RECRUITING",
    "ENROLLING_BY_INVITATION",
    "COMPLETED",
    "TERMINATED",
    "SUSPENDED",
    "WITHDRAWN",
    "UNKNOWN",
]

# Vocab fallback when the therapy-area registry is empty/unavailable.
FALLBACK_INDICATIONS = ["MASH", "AUD", "ALD"]

_T = LandscapeTrial

# The trial filter schema (P019-S001). `phase` is ordinal over phase_rank
# (1..4) so gte/lte work; the display string lives in ROW_FIELDS as `phase`.
TRIAL_SCHEMA: dict[str, FieldSpec] = {
    "nct_id": FieldSpec("nct_id", "NCT ID", "string", ["eq", "contains"], _T.nct_id, sortable=True),
    "indication": FieldSpec("indication", "Indication", "enum", ["eq", "in"], _T.indication, facetable=True),
    "asset": FieldSpec("asset", "Asset", "string", ["contains", "eq"], _T.asset),
    "moa_class": FieldSpec("moa_class", "MoA class", "string", ["contains", "eq", "in"], _T.moa_class, facetable=True),
    "sponsor": FieldSpec("sponsor", "Sponsor", "string", ["contains", "eq"], _T.sponsor_norm),
    "phase": FieldSpec("phase", "Phase", "ordinal", ["eq", "gte", "lte", "in"], _T.phase_rank, sortable=True, facetable=True),
    "status": FieldSpec("status", "Status", "enum", ["eq", "in"], _T.status, values=TRIAL_STATUS_VALUES, sortable=True, facetable=True),
    "enrollment": FieldSpec("enrollment", "Enrollment", "number", ["gte", "lte", "between"], _T.enrollment, sortable=True),
    "locations_count": FieldSpec("locations_count", "Sites", "number", ["gte", "lte"], _T.locations_count, sortable=True),
    "start_date": FieldSpec("start_date", "Start date", "date", ["gte", "lte", "between"], _T.start_date, sortable=True),
    "primary_completion_date": FieldSpec("primary_completion_date", "Primary completion", "date", ["gte", "lte", "between"], _T.primary_completion_date, sortable=True),
    "completion_date": FieldSpec("completion_date", "Completion", "date", ["gte", "lte", "between"], _T.completion_date, sortable=True),
    "title": FieldSpec("title", "Title", "string", ["contains"], _T.title),
}

_I = InvestigatorProfile

# The investigator/KOL filter schema (P020-S001) over the investigator_profiles
# projection (one row per person — see app/investigator_profiles.py).
# `max_phase` mirrors the trial screener's `phase`: ordinal over max_phase_rank
# so gte/lte work. `indication` is membership in the profile's indications
# ARRAY (any trial in that indication); vocab is dynamic (therapy-area registry).
INVESTIGATOR_SCHEMA: dict[str, FieldSpec] = {
    "name": FieldSpec("name", "Name", "string", ["contains", "eq"], _I.display_name),
    "affiliation": FieldSpec("affiliation", "Affiliation", "string", ["contains"], _I.affiliation),
    "trial_count": FieldSpec("trial_count", "Trials", "number", ["gte", "lte"], _I.trial_count, sortable=True),
    "max_phase": FieldSpec("max_phase", "Max phase", "ordinal", ["eq", "gte", "lte"], _I.max_phase_rank, sortable=True, facetable=True),
    "indication": FieldSpec("indication", "Indication", "enum", ["eq", "in"], _I.indications, array=True),
    "centrality": FieldSpec("centrality", "Centrality", "number", ["gte"], _I.centrality, sortable=True),
    "last_trial_start": FieldSpec("last_trial_start", "Last trial start", "date", ["gte", "lte"], _I.last_trial_start, sortable=True),
}

# entity_type → filter schema. Adding a screener = adding an entry here.
SCHEMAS: dict[str, dict[str, FieldSpec]] = {
    "trial": TRIAL_SCHEMA,
    "investigator": INVESTIGATOR_SCHEMA,
}

# entity_type → ORM model the screen selects/counts over.
ENTITY_MODELS: dict[str, type] = {
    "trial": LandscapeTrial,
    "investigator": InvestigatorProfile,
}

# entity_type → ordered (output name, column) pairs serialized per row.
ROW_FIELDS: dict[str, list[tuple[str, Any]]] = {
    "trial": [
        ("nct_id", _T.nct_id),
        ("title", _T.title),
        ("indication", _T.indication),
        ("asset", _T.asset),
        ("moa_class", _T.moa_class),
        ("sponsor", _T.sponsor_norm),
        ("phase", _T.phase),
        ("phase_rank", _T.phase_rank),
        ("status", _T.status),
        ("enrollment", _T.enrollment),
        ("locations_count", _T.locations_count),
        ("start_date", _T.start_date),
        ("primary_completion_date", _T.primary_completion_date),
        ("url", _T.url),
    ],
    "investigator": [
        ("name", _I.display_name),
        ("affiliation", _I.affiliation),
        ("trial_count", _I.trial_count),
        ("max_phase_rank", _I.max_phase_rank),
        ("indications", _I.indications),
        ("sponsors", _I.sponsors),
        ("centrality", _I.centrality),
        ("last_trial_start", _I.last_trial_start),
    ],
}

# Default sort when the request doesn't specify one. Trials: next readouts
# first (P019), with nct_id as a stable pagination tiebreaker. Investigators:
# most-involved KOLs first (P020), name_norm as the tiebreaker.
DEFAULT_SORT: dict[str, list[Any]] = {
    "trial": [_T.primary_completion_date.asc().nullslast(), _T.nct_id.asc()],
    "investigator": [_I.trial_count.desc().nullslast(), _I.name_norm.asc()],
}

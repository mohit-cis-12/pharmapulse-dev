"""Ontology / controlled-vocabulary API (D10 — P070 S001/S003, slice 2.3).

  * GET  /ontology/terms?dimension=&q=          — browse/search terms + synonyms
  * GET  /ontology/terms/{term_id}/ancestors    — DAG roll-up (parent TAs)
  * GET  /ontology/terms/{term_id}/descendants  — DAG roll-down (sub-indications)
  * POST /ontology/normalize {text, dimension}  — resolve a label to its term

All endpoints require a signed-in user.
"""
from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import ontology as ontology_service
from app.database import get_db
from app.dependencies import get_current_user
from app.models.ontology import OntologySynonym, OntologyTerm

router = APIRouter(tags=["ontology"], dependencies=[Depends(get_current_user)])


class TermOut(BaseModel):
    id: str
    dimension: str
    canonical_label: str
    definition: str | None = None
    status: str
    version: int
    synonyms: list[str] = []


class NormalizeIn(BaseModel):
    text: str
    dimension: str


class NormalizeOut(BaseModel):
    term_id: str
    canonical_label: str
    dimension: str


def _term_out(term: OntologyTerm, synonyms: list[str] | None = None) -> TermOut:
    return TermOut(
        id=str(term.id),
        dimension=term.dimension,
        canonical_label=term.canonical_label,
        definition=term.definition,
        status=term.status,
        version=term.version,
        synonyms=synonyms or [],
    )


def _parse_uuid(term_id: str) -> uuid.UUID:
    try:
        return uuid.UUID(term_id)
    except (ValueError, AttributeError):
        raise HTTPException(status_code=400, detail="invalid term_id")


@router.get("/ontology/terms", response_model=list[TermOut])
def list_terms(
    db: Session = Depends(get_db),
    dimension: str = Query(...),
    q: str | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
) -> list[TermOut]:
    """Terms in a dimension (optionally filtered by ``q`` over label + synonyms)."""
    stmt = select(OntologyTerm).where(OntologyTerm.dimension == dimension)
    if q:
        like = f"%{q.strip().lower()}%"
        syn_match = select(OntologySynonym.term_id).where(
            OntologySynonym.synonym_norm.like(like)
        )
        stmt = stmt.where(
            OntologyTerm.label_norm.like(like) | OntologyTerm.id.in_(syn_match)
        )
    stmt = stmt.order_by(OntologyTerm.canonical_label).limit(limit)
    terms = db.execute(stmt).scalars().all()
    if not terms:
        return []

    # Batch-load synonyms for the returned terms.
    by_term: dict[uuid.UUID, list[str]] = {}
    for tid, syn in db.execute(
        select(OntologySynonym.term_id, OntologySynonym.synonym).where(
            OntologySynonym.term_id.in_([t.id for t in terms])
        )
    ):
        by_term.setdefault(tid, []).append(syn)
    return [_term_out(t, by_term.get(t.id, [])) for t in terms]


@router.get("/ontology/terms/{term_id}/ancestors", response_model=list[TermOut])
def term_ancestors(term_id: str, db: Session = Depends(get_db)) -> list[TermOut]:
    return [_term_out(t) for t in ontology_service.ancestors(db, _parse_uuid(term_id))]


@router.get("/ontology/terms/{term_id}/descendants", response_model=list[TermOut])
def term_descendants(term_id: str, db: Session = Depends(get_db)) -> list[TermOut]:
    return [_term_out(t) for t in ontology_service.descendants(db, _parse_uuid(term_id))]


@router.post("/ontology/normalize", response_model=NormalizeOut)
def normalize_term(body: NormalizeIn, db: Session = Depends(get_db)) -> NormalizeOut:
    term = ontology_service.normalize(db, body.text, body.dimension)
    if term is None:
        raise HTTPException(status_code=404, detail="no matching term")
    return NormalizeOut(
        term_id=str(term.id),
        canonical_label=term.canonical_label,
        dimension=term.dimension,
    )

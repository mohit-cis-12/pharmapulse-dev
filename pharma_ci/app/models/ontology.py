"""Ontology / controlled-vocabulary master-data models (D10 — P070 S001, slice 2.3).

The shared substrate that makes fielded values *comparable and groupable*: one
store for every controlled vocabulary (indication / MoA / modality …) with
synonyms, a DAG hierarchy, and mappings to standard external vocabularies. It is
what lets "GLP-1" == "GLP-1 RA" and lets MASH roll up to both Cardiometabolic
*and* Liver disease (the multi-parent DAG).

Four tables:

* ``ontology_terms``     — one row per canonical term in a ``dimension``
  ('indication' | 'moa' | 'modality'). ``label_norm`` is the lowercase identity
  key; (dimension, label_norm) is unique.
* ``ontology_synonyms``  — alternate spellings / abbreviations that resolve to a
  term (NASH → MASH). ``synonym_norm`` is the lowercase match key.
* ``ontology_relations`` — parent→child hierarchy edges. A DAG, not a tree: a
  term may have multiple parents (MASH under Cardiometabolic + Liver disease).
  Acyclicity is a seed-discipline invariant, not a DB constraint (MVP).
* ``ontology_xrefs``     — mappings to external standard vocabularies
  (MeSH / ATC / MedDRA) for interoperability.

``dimension`` / ``status`` / ``type`` / ``relation`` / ``vocab`` are strings, not
DB enums, so new kinds can be added without a migration (repo convention).
"""
from __future__ import annotations

import uuid

from sqlalchemy import Column, DateTime, Integer, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.sql import func

from app.database import Base


class OntologyTerm(Base):
    """A canonical controlled-vocabulary term within one dimension."""

    __tablename__ = "ontology_terms"
    __table_args__ = (
        UniqueConstraint("dimension", "label_norm", name="uq_ontology_term_dim_norm"),
    )

    id = Column(PGUUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    # indication | moa | modality (string, not enum — extensible).
    dimension = Column(String(32), nullable=False, index=True)
    canonical_label = Column(String(255), nullable=False)
    label_norm = Column(String(255), nullable=False, index=True)  # lowercase identity key
    definition = Column(Text, nullable=True)
    status = Column(String(16), nullable=False, default="active")
    version = Column(Integer, nullable=False, default=1)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    def __repr__(self) -> str:  # pragma: no cover
        return f"<OntologyTerm {self.dimension}:{self.canonical_label!r} {self.id}>"


class OntologySynonym(Base):
    """An alternate spelling / abbreviation that resolves to a term."""

    __tablename__ = "ontology_synonyms"
    __table_args__ = (
        UniqueConstraint("term_id", "synonym_norm", name="uq_ontology_synonym_term_norm"),
    )

    id = Column(PGUUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    term_id = Column(PGUUID(as_uuid=True), nullable=False, index=True)
    synonym = Column(String(255), nullable=False)
    synonym_norm = Column(String(255), nullable=False, index=True)  # lowercase match key
    type = Column(String(32), nullable=False, default="variant")  # variant | abbrev | …

    def __repr__(self) -> str:  # pragma: no cover
        return f"<OntologySynonym {self.synonym!r} -> {self.term_id}>"


class OntologyRelation(Base):
    """A parent→child hierarchy edge (DAG; multi-parent allowed)."""

    __tablename__ = "ontology_relations"
    __table_args__ = (
        UniqueConstraint(
            "parent_id", "child_id", "relation", name="uq_ontology_relation_edge"
        ),
    )

    id = Column(PGUUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    parent_id = Column(PGUUID(as_uuid=True), nullable=False, index=True)
    child_id = Column(PGUUID(as_uuid=True), nullable=False, index=True)
    relation = Column(String(16), nullable=False, default="is_a")  # is_a | part_of

    def __repr__(self) -> str:  # pragma: no cover
        return f"<OntologyRelation {self.parent_id} -{self.relation}-> {self.child_id}>"


class OntologyXref(Base):
    """A mapping of a term to an external standard vocabulary identifier."""

    __tablename__ = "ontology_xrefs"
    __table_args__ = (
        UniqueConstraint("vocab", "external_id", name="uq_ontology_xref_vocab_external"),
    )

    id = Column(PGUUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    term_id = Column(PGUUID(as_uuid=True), nullable=False, index=True)
    vocab = Column(String(16), nullable=False)  # MeSH | ATC | MedDRA
    external_id = Column(String(64), nullable=False)

    def __repr__(self) -> str:  # pragma: no cover
        return f"<OntologyXref {self.vocab}:{self.external_id} -> {self.term_id}>"

"""Graph-memory models — the temporal knowledge graph that backs the
Predictive Pharma Intelligence layer (Plan: "graph memory + foresight engine").

Two plain queryable tables, indexed for neighborhood traversal, deliberately kept
behind ``app.graph.store.GraphStore`` so the substrate can later become Apache AGE
(an in-Postgres graph extension) or Neo4j without touching callers:

* ``kg_nodes`` — one row per canonical entity (company / asset / molecule / target /
  moa_class / indication / trial / catalyst / person …). Identity is
  ``(node_type, key)`` where ``key`` is the normalized form, so re-builds upsert.
* ``kg_edges`` — one row per typed, dated relationship. Edges are **bi-temporal**
  (the Graphiti pattern): ``t_event`` is when the fact happened, ``t_ingested`` when
  we recorded it, and ``t_valid`` / ``t_invalid`` bound the interval the fact is
  believed true — so a superseded fact is *invalidated, not deleted*, which yields
  point-in-time "as-of date" graph queries.

``node_type`` / ``rel_type`` are strings (not DB enums) so new kinds need no
migration, mirroring the ``intelligence`` tables.
"""
from __future__ import annotations

import uuid

from sqlalchemy import (
    Column,
    DateTime,
    Float,
    Index,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.sql import func

from app.database import Base


class KgNode(Base):
    """A canonical entity in the knowledge graph."""

    __tablename__ = "kg_nodes"
    __table_args__ = (
        UniqueConstraint("node_type", "key", name="uq_kg_nodes_type_key"),
        Index("ix_kg_nodes_type", "node_type"),
        Index("ix_kg_nodes_key", "key"),
    )

    id = Column(PGUUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    # company | asset | molecule | target | moa_class | indication | trial |
    # catalyst | person | document | deal
    node_type = Column(String(32), nullable=False)
    # Canonical/normalized identity within the type (lower-cased name, nct_id, …).
    key = Column(String(512), nullable=False)
    label = Column(String(512), nullable=False)  # human display name
    meta = Column(JSONB, nullable=True)           # type-specific props (phase, moa, dates…)
    t_ingested = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=True
    )

    def __repr__(self) -> str:  # pragma: no cover
        return f"<KgNode {self.node_type}:{self.key!r}>"


class KgEdge(Base):
    """A typed, dated, bi-temporal relationship between two nodes."""

    __tablename__ = "kg_edges"
    __table_args__ = (
        UniqueConstraint("dedup_key", name="uq_kg_edges_dedup_key"),
        Index("ix_kg_edges_src", "src_id"),
        Index("ix_kg_edges_dst", "dst_id"),
        Index("ix_kg_edges_rel", "rel_type"),
        Index("ix_kg_edges_event", "t_event"),
    )

    id = Column(PGUUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    src_id = Column(PGUUID(as_uuid=True), nullable=False)
    dst_id = Column(PGUUID(as_uuid=True), nullable=False)
    # develops | targets | has_moa | studies | sponsored_by | investigates |
    # competes_with | read_out | approved | crl | terminated | slipped |
    # partnered | mentions | cites
    rel_type = Column(String(48), nullable=False)
    weight = Column(Float, nullable=False, default=1.0)
    t_event = Column(DateTime(timezone=True), nullable=True)      # when it happened
    t_ingested = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    t_valid = Column(DateTime(timezone=True), nullable=True)      # interval start
    t_invalid = Column(DateTime(timezone=True), nullable=True)    # null = still believed true
    meta = Column(JSONB, nullable=True)
    # Stable identity so rebuilds upsert instead of duplicating.
    dedup_key = Column(String(512), nullable=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    def __repr__(self) -> str:  # pragma: no cover
        return f"<KgEdge {self.rel_type} {self.src_id}->{self.dst_id}>"

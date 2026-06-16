"""Entity-resolution master-data models (D10 — P068 S001 + P069 S001, slice 2.1).

Four tables that turn string-keyed entities into canonical-ID master data:

* ``canonical_entities`` — one row per resolved entity (company / asset / trial /
  person) with a stable opaque UUID. ``merged_into`` is the alias-forwarding
  pointer: a merged ID is never deleted, it permanently resolves to the survivor
  (FIGI-style — old references can't orphan).
* ``entity_symbology``   — the cross-source identifier map (NCT / SEC_CIK /
  TICKER / INN / INTERNAL → canonical_id), one external ID per entity per scheme.
* ``entity_merges``      — the merge audit log (who/what merged which entity into
  which, how confident, and whether it was reverted). Reversibility is the
  guard-rail against the worst failure mode: a silent false merge.
* ``resolution_queue``   — ambiguous mentions awaiting a human merge/new/skip
  decision (mirrors the dedup-review pattern), with the scored top candidates
  frozen in JSONB as evidence.

``entity_type`` / ``scheme`` / ``method`` / ``status`` are strings, not DB enums,
so new kinds can be added without a migration (repo convention).
"""
from __future__ import annotations

import uuid

from sqlalchemy import Column, DateTime, Float, String, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.sql import func

from app.database import Base


class CanonicalEntity(Base):
    """A canonical entity with a stable, opaque ID (P069: survives renames)."""

    __tablename__ = "canonical_entities"

    id = Column(PGUUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    entity_type = Column(String(32), nullable=False, index=True)  # company|asset|trial|person
    name = Column(String(512), nullable=False, index=True)
    name_norm = Column(String(512), nullable=False, index=True)  # lowercase identity key
    # Alias-forwarding: when this entity is merged away, the survivor's id.
    # Never deleted — old IDs always resolve (follow the chain).
    merged_into = Column(PGUUID(as_uuid=True), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    def __repr__(self) -> str:  # pragma: no cover
        return f"<CanonicalEntity {self.entity_type} {self.name!r} {self.id}>"


class EntitySymbology(Base):
    """An external identifier mapped to a canonical entity (P069 symbology)."""

    __tablename__ = "entity_symbology"
    __table_args__ = (
        UniqueConstraint("scheme", "external_id", name="uq_symbology_scheme_external_id"),
    )

    id = Column(PGUUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    canonical_id = Column(PGUUID(as_uuid=True), nullable=False, index=True)
    scheme = Column(String(32), nullable=False)  # NCT | SEC_CIK | TICKER | INN | INTERNAL
    external_id = Column(String(128), nullable=False)
    confidence = Column(Float, nullable=True)
    source = Column(String(64), nullable=True)  # e.g. ct_gov
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    def __repr__(self) -> str:  # pragma: no cover
        return f"<EntitySymbology {self.scheme}:{self.external_id} -> {self.canonical_id}>"


class EntityMerge(Base):
    """Audit log of one entity merged into another (reversible — P068 §10)."""

    __tablename__ = "entity_merges"

    id = Column(PGUUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    src_canonical_id = Column(PGUUID(as_uuid=True), nullable=False, index=True)
    dst_canonical_id = Column(PGUUID(as_uuid=True), nullable=False, index=True)
    method = Column(String(32), nullable=False)  # exact_alias | fuzzy_auto | review
    confidence = Column(Float, nullable=True)
    decided_by = Column(String(128), nullable=False)  # 'system' or a user email
    decided_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    reverted_at = Column(DateTime(timezone=True), nullable=True)

    def __repr__(self) -> str:  # pragma: no cover
        return f"<EntityMerge {self.src_canonical_id} -> {self.dst_canonical_id} ({self.method})>"


class ResolutionQueueItem(Base):
    """An ambiguous mention awaiting a human merge/new/skip decision."""

    __tablename__ = "resolution_queue"

    id = Column(PGUUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    mention = Column(String(512), nullable=False)
    entity_type = Column(String(32), nullable=False, index=True)
    # Free-form caller context + the provisional entity id minted for this
    # mention (key 'provisional_id'), so a decision can locate it later.
    context = Column(JSONB, nullable=True)
    # Frozen evidence: top-scored candidates [{canonical_id, name, score}, ...].
    candidates = Column(JSONB, nullable=False)
    status = Column(String(16), nullable=False, default="pending", index=True)
    # pending | merged | new_entity | skipped
    resolved_canonical_id = Column(PGUUID(as_uuid=True), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    resolved_at = Column(DateTime(timezone=True), nullable=True)
    resolved_by = Column(String(128), nullable=True)

    def __repr__(self) -> str:  # pragma: no cover
        return f"<ResolutionQueueItem {self.entity_type} {self.mention!r} {self.status}>"

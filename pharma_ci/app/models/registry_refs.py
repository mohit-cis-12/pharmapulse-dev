"""Multi-registry trial references (slice 4.1 — D11 P075-S001 MVP).

One row per ``(registry, registry_id)`` pulled from a non-CT.gov clinical-trial
registry — EU **CTIS** or WHO **ICTRP** — by
``workers.registry_tasks.sync_registries``. These are deliberately *coverage*
records kept OUT of the landscape model (``landscape_trials``): the MVP links a
registry entry to a canonical trial only on an **explicit cross-reference** (a
registry record's secondary IDs carry an ``NCT`` number that matches a tracked
``landscape_trials.nct_id``) — never by similarity — so a registry-only trial
can NEVER inflate a landscape / screener count. When a cross-ref is found,
``linked`` flips ``True`` and ``nct_id`` is set; the trial page's registries
panel (``GET /trials/{nct}/registries``) reads these rows for the matched NCT.

``raw`` holds a trimmed copy of the source record (provenance, principle #17),
not the full payload — the registries' endpoint/criteria blobs are huge and
unused here.
"""
from __future__ import annotations

import uuid

from sqlalchemy import (
    Boolean,
    Column,
    DateTime,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.sql import func

from app.database import Base


class TrialRegistryRef(Base):
    """A trial record from a secondary registry (CTIS / ICTRP)."""

    __tablename__ = "trial_registry_refs"
    __table_args__ = (
        UniqueConstraint("registry", "registry_id", name="uq_registry_ref_identity"),
    )

    id = Column(PGUUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    # Which registry this row came from: 'ctis' | 'ictrp'.
    registry = Column(String(16), nullable=False, index=True)
    # The registry's own trial id (CTIS ctNumber / ICTRP TrialID).
    registry_id = Column(String(64), nullable=False)
    # Set ONLY when an explicit cross-ref links this record to a tracked CT.gov
    # study; null for registry-only trials (which never enter landscape counts).
    nct_id = Column(String(32), nullable=True, index=True)
    title = Column(Text, nullable=True)
    status = Column(String(64), nullable=True)
    sponsor = Column(String(512), nullable=True)
    # The therapy-area key whose search produced this record (MASH/AUD/ALD/…).
    indication = Column(String(32), nullable=True, index=True)
    # Trimmed source record (provenance) — never the full registry payload.
    raw = Column(JSONB, nullable=True)
    # True once an NCT cross-ref has linked this record to a canonical trial.
    linked = Column(Boolean, nullable=False, default=False)
    fetched_at = Column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    def __repr__(self) -> str:  # pragma: no cover
        return f"<TrialRegistryRef {self.registry}:{self.registry_id} linked={self.linked}>"

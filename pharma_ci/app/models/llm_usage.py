"""LLM cost ledger (P0-D1 / P4-D4) — per-call token + cost metering.

One row per LLM call, tagged by ``workload`` (catalyst | enrich | brief | …) and, where derivable,
``indication`` / ``article_id``. The evidence layer behind the cost-flat guarantee (P4-D2): you can't
prove "flat spend at 1000× indications" in production without metering. ``P4-F3`` later converts this
to a TimescaleDB hypertable + retention (a deliberate host op).

SCHEMA OWNED BY ``scripts/create_llm_usage_table.py``; ORM model only. Composite PK ``(id, created_at)``
(hypertable-ready), so the model declares both as primary_key.
"""
from __future__ import annotations

import uuid

from sqlalchemy import Column, DateTime, Integer, Numeric, String
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.sql import func

from app.database import Base


class LlmUsage(Base):
    """One metered LLM call."""

    __tablename__ = "llm_usage"

    id = Column(PGUUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    workload = Column(String(48), nullable=False)            # catalyst | enrich | brief | relevance | …
    model = Column(String(100), nullable=True)
    prompt_tokens = Column(Integer, nullable=False, server_default="0")
    completion_tokens = Column(Integer, nullable=False, server_default="0")
    est_cost_usd = Column(Numeric(12, 6), nullable=False, server_default="0")
    tenant_id = Column(PGUUID(as_uuid=True), nullable=True)
    indication = Column(String(32), nullable=True)
    article_id = Column(PGUUID(as_uuid=True), nullable=True)
    # Part of the composite PK (hypertable partition key); declared PK so the ORM can map it.
    created_at = Column(DateTime(timezone=True), primary_key=True, server_default=func.now(), nullable=False)

    def __repr__(self) -> str:  # pragma: no cover
        return f"<LlmUsage {self.workload} {self.prompt_tokens}+{self.completion_tokens}tok>"

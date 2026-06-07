"""Admin action audit log (Plan.txt G101) — who changed what, when."""
from __future__ import annotations

import uuid

from sqlalchemy import Column, DateTime, String, Text
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.sql import func

from app.database import Base


class AdminAuditLog(Base):
    """One admin mutation (create/update/delete of config, merges, etc.)."""

    __tablename__ = "admin_audit_log"

    id = Column(PGUUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id = Column(PGUUID(as_uuid=True), nullable=True, index=True)
    user_email = Column(String(512), nullable=True)
    action = Column(String(128), nullable=False, index=True)  # e.g. therapy_area.create
    target = Column(String(512), nullable=True)
    detail = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False, index=True)

    def __repr__(self) -> str:  # pragma: no cover
        return f"<AdminAuditLog {self.action} by={self.user_email!r}>"

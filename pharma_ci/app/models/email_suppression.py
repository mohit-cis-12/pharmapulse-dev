"""Email suppression list — addresses we must never email (bounces/unsubscribes)."""
from __future__ import annotations

import uuid

from sqlalchemy import Column, DateTime, String
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.sql import func

from app.database import Base


class EmailSuppression(Base):
    __tablename__ = "email_suppressions"

    id = Column(PGUUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    email = Column(String(512), nullable=False, unique=True, index=True)
    reason = Column(String(255), nullable=True)  # bounce | unsubscribe | manual
    created_at = Column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    def __repr__(self) -> str:
        return f"<EmailSuppression {self.email!r} ({self.reason})>"

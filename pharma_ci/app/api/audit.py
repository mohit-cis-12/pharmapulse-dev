"""Admin audit-log API (Plan.txt G101).

  GET /admin/audit-log — recent admin actions (admin only).
"""
from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import get_db
from app.dependencies import require_admin
from app.models.audit import AdminAuditLog

router = APIRouter(prefix="/admin", tags=["audit"])


class AuditItem(BaseModel):
    id: str
    user_email: str | None
    action: str
    target: str | None
    detail: str | None
    created_at: datetime | None


@router.get("/audit-log", response_model=list[AuditItem])
def audit_log(
    limit: int = Query(default=100, ge=1, le=500),
    db: Session = Depends(get_db),
    _admin=Depends(require_admin),
) -> list[AuditItem]:
    rows = list(db.execute(
        select(AdminAuditLog).order_by(AdminAuditLog.created_at.desc()).limit(limit)
    ).scalars())
    return [
        AuditItem(id=str(r.id), user_email=r.user_email, action=r.action,
                  target=r.target, detail=r.detail, created_at=r.created_at)
        for r in rows
    ]

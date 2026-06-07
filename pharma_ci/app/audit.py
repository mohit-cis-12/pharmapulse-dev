"""Admin audit helper (Plan.txt G101) — record a mutation, never break the request."""
from __future__ import annotations

import logging

from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)


def record(db: Session, user, action: str, *, target: str | None = None, detail: str | None = None) -> None:
    """Write an admin-audit row. Best-effort: a logging failure must not break the action."""
    try:
        from app.models.audit import AdminAuditLog

        db.add(AdminAuditLog(
            user_id=getattr(user, "id", None),
            user_email=getattr(user, "email", None),
            action=action[:128],
            target=(target or None) and target[:512],
            detail=(detail or None) and detail[:2000],
        ))
        db.commit()
    except Exception as exc:  # noqa: BLE001 - audit must never break the request
        logger.warning("audit record failed (%s): %s", action, exc)
        try:
            db.rollback()
        except Exception:  # noqa: BLE001
            pass

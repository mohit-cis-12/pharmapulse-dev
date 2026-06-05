"""Source-health API — a health snapshot + a manual 'check now' trigger.

* ``GET  /source-health``        — counts by health + the unhealthy source list
                                    (any signed-in user; drives the UI banner).
* ``POST /source-health/check``  — run the monitor now (alerts on transitions);
                                    requires the ``config.sources`` permission.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.database import get_db
from app.dependencies import get_current_user, require_permission
from app.monitoring import evaluate, run_health_check

router = APIRouter(
    prefix="/source-health", tags=["source-health"],
    dependencies=[Depends(get_current_user)],
)


@router.get("")
def health_snapshot(db: Session = Depends(get_db)) -> dict:
    return evaluate(db)


@router.post("/check", dependencies=[Depends(require_permission("config.sources"))])
def run_check(db: Session = Depends(get_db)) -> dict:
    return run_health_check(db, notify=True)

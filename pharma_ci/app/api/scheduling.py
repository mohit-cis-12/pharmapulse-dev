"""Scheduling-health admin API (P4-A8) — surface "what's due, what's stale" at scale.

  GET /admin/scheduling/health  — per-tier freshness rollup (indications / due_now / overdue /
                                  oldest_fetch_at) for a channel; admin-only.

Reads the registry's freshness via ``app.scheduling.scheduling_health`` (constant-size payload —
few tiers — regardless of indication count), so a silently-stalled longtail tier is queryable.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.database import get_db
from app.dependencies import require_admin
from app.scheduling import scheduling_health

router = APIRouter(prefix="/admin/scheduling", tags=["scheduling"])


@router.get("/health")
def scheduling_health_endpoint(
    channel: str = "publisher",
    db: Session = Depends(get_db),
    _admin=Depends(require_admin),
) -> dict:
    """Per-tier freshness rollup for the given channel (default ``publisher``)."""
    return scheduling_health(db, channel=channel)

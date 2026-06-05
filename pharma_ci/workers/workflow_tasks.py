"""Celery tasks that drive user-configured workflows.

``tick_workflows`` runs every 15 min (see celery beat) and enqueues any
schedule workflow that is due; ``run_workflow_task`` executes one workflow via
``app.workflows_runtime.run_workflow``.
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone

from app.database import SessionLocal
from app.models.workflow import Workflow
from app.workflows_runtime import run_workflow
from workers.celery_app import celery_app

logger = logging.getLogger(__name__)


def _is_due(wf: Workflow, now: datetime) -> bool:
    """True when a schedule workflow should run on this tick.

    Fires once per scheduled time: at the first tick at/after today's
    HH:MM (for weekly, only on the matching weekday) provided it hasn't
    already run since that scheduled moment.
    """
    if not wf.enabled or wf.trigger_type != "schedule":
        return False
    if wf.frequency == "weekly" and wf.day_of_week is not None:
        if now.weekday() != int(wf.day_of_week):
            return False
    scheduled = now.replace(
        hour=int(wf.hour or 0), minute=int(wf.minute or 0), second=0, microsecond=0
    )
    if now < scheduled:
        return False
    if wf.last_run_at is not None and wf.last_run_at >= scheduled:
        return False
    return True


@celery_app.task(name="workers.workflow_tasks.tick_workflows")
def tick_workflows() -> dict:
    """Enqueue every schedule workflow that is due right now."""
    now = datetime.now(timezone.utc)
    queued = 0
    with SessionLocal() as db:
        workflows = (
            db.query(Workflow)
            .filter(Workflow.enabled.is_(True), Workflow.trigger_type == "schedule")
            .all()
        )
        due_ids = [str(wf.id) for wf in workflows if _is_due(wf, now)]
    for wid in due_ids:
        run_workflow_task.delay(wid)
        queued += 1
    if queued:
        logger.info("tick_workflows: queued %d workflow(s)", queued)
    return {"queued": queued}


@celery_app.task(name="workers.workflow_tasks.run_workflow_task")
def run_workflow_task(workflow_id: str) -> dict:
    """Execute one workflow by id."""
    with SessionLocal() as db:
        wf = db.get(Workflow, workflow_id)
        if wf is None:
            logger.warning("run_workflow_task: workflow %s not found", workflow_id)
            return {"ok": False, "reason": "not found"}
        run = run_workflow(db, wf)
        return {"ok": True, "status": run.status, "item_count": run.item_count}

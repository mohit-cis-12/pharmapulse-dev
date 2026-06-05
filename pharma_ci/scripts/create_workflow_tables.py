"""Create the workflow tables and seed the default daily digest.

Mirrors ``create_allowlist_table.py`` — tables are created with ``create_all``
(idempotent), then a default "Daily CI Digest" workflow is seeded only if no
workflows exist yet. This preserves the old hardcoded 07:00 digest behaviour
while making it editable in the Workflow tab.

Run with:  python scripts/create_workflow_tables.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import app.models  # noqa: F401,E402  — registers every model on Base.metadata
from app.database import Base, SessionLocal, engine  # noqa: E402
from app.models.workflow import Workflow, WorkflowRun  # noqa: E402


def create() -> None:
    Base.metadata.create_all(
        bind=engine, tables=[Workflow.__table__, WorkflowRun.__table__]
    )
    print("create_workflow_tables: ensured workflows + workflow_runs tables exist.")

    with SessionLocal() as db:
        if db.query(Workflow).first() is None:
            db.add(
                Workflow(
                    name="Daily CI Digest",
                    enabled=True,
                    trigger_type="schedule",
                    frequency="daily",
                    hour=7,
                    minute=0,
                    scope={
                        "indications": [],
                        "min_priority": "any",
                        "event_types": [],
                        "window_hours": 24,
                    },
                    action="digest",
                    delivery={"email_recipients": [], "slack": False, "mode": "review"},
                )
            )
            db.commit()
            print("create_workflow_tables: seeded default 'Daily CI Digest' workflow.")
        else:
            print("create_workflow_tables: workflows already exist — left as-is.")


if __name__ == "__main__":
    create()

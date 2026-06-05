"""Create the email_suppressions table (idempotent). Runs in the init chain.

Run:  python scripts/create_email_suppression_table.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import app.models  # noqa: F401,E402  — registers models on Base.metadata
from app.database import Base, engine  # noqa: E402
from app.models.email_suppression import EmailSuppression  # noqa: E402


def create() -> None:
    Base.metadata.create_all(bind=engine, tables=[EmailSuppression.__table__])
    print("create_email_suppression_table: ensured email_suppressions table exists.")


if __name__ == "__main__":
    create()

"""Add login-tracking columns to ``users`` (for the Morning Brief).

``last_login_at`` / ``previous_login_at`` let the brief show "what changed since
your last login". Idempotent via IF NOT EXISTS — safe to re-run in the init chain.

Run with:  python scripts/add_user_login_columns.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import text  # noqa: E402

from app.database import engine  # noqa: E402

_STATEMENTS = [
    "ALTER TABLE users ADD COLUMN IF NOT EXISTS last_login_at TIMESTAMPTZ",
    "ALTER TABLE users ADD COLUMN IF NOT EXISTS previous_login_at TIMESTAMPTZ",
]


def apply() -> None:
    with engine.begin() as conn:
        for stmt in _STATEMENTS:
            conn.execute(text(stmt))
    print("add_user_login_columns: ensured users.last_login_at + previous_login_at exist.")


if __name__ == "__main__":
    apply()

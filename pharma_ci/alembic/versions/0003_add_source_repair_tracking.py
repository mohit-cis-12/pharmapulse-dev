"""Add last_repair_attempted_at column to sources.

Revision ID: 0003_source_repair
Revises: 0002_matched_company
Create Date: 2026-07-07
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op

revision: str = "0003_source_repair"
down_revision: Union[str, None] = "0002_matched_company"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Idempotent, same pattern as 0002: fresh DBs already have this column via
    # Base.metadata.create_all() (it's on the current ORM model); this adds it to
    # already-existing databases.
    op.execute(
        "ALTER TABLE sources "
        "ADD COLUMN IF NOT EXISTS last_repair_attempted_at TIMESTAMPTZ"
    )


def downgrade() -> None:
    op.execute(
        "ALTER TABLE sources DROP COLUMN IF EXISTS last_repair_attempted_at"
    )

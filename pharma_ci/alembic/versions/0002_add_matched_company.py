"""Add matched_company column to article_alert_outputs.

Revision ID: 0002_matched_company
Revises: 0001_initial
Create Date: 2026-05-20
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op

revision: str = "0002_matched_company"
down_revision: Union[str, None] = "0001_initial"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Idempotent: 0001 builds the schema via Base.metadata.create_all(), which on a
    # fresh database already includes this column (it exists on the current ORM
    # model). On older databases created before the column existed, this adds it.
    # IF NOT EXISTS makes the migration safe in both cases.
    op.execute(
        "ALTER TABLE article_alert_outputs "
        "ADD COLUMN IF NOT EXISTS matched_company VARCHAR(256)"
    )


def downgrade() -> None:
    op.execute(
        "ALTER TABLE article_alert_outputs DROP COLUMN IF EXISTS matched_company"
    )

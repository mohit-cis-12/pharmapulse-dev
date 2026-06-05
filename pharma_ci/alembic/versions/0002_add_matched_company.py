"""Add matched_company column to article_alert_outputs.

Revision ID: 0002_matched_company
Revises: 0001_initial
Create Date: 2026-05-20
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0002_matched_company"
down_revision: Union[str, None] = "0001_initial"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "article_alert_outputs",
        sa.Column("matched_company", sa.String(256), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("article_alert_outputs", "matched_company")

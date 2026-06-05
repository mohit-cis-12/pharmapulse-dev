"""Initial schema — all tables, pgvector + TimescaleDB extensions, hypertables.

Revision ID: 0001_initial
Revises:
Create Date: 2026-05-17

This migration builds the full schema directly from the ORM metadata and then
performs the TimescaleDB-specific surgery that cannot be expressed in plain
SQLAlchemy models:

* enables the ``vector`` and ``timescaledb`` extensions;
* converts ``source_crawl_runs``, ``raw_documents`` and ``articles`` into
  TimescaleDB hypertables;
* adds the HNSW index on ``article_embeddings.embedding``.

TimescaleDB constraint reconciliation
-------------------------------------
TimescaleDB requires that every unique index / primary key on a hypertable
includes the partitioning (time) column, and it cannot be the *target* of a
foreign key. The ORM models keep the clean ``UUID`` primary keys and foreign
keys for join inference and clarity; here we reshape the physical schema:

* the three hypertables get a composite primary key ``(id, <time_col>)``;
* ``raw_documents.url_hash`` uniqueness becomes ``(url_hash, fetched_at)``;
* foreign keys *pointing into* the hypertables are dropped — referential
  integrity for those edges is enforced in the application layer.
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op

from app.database import Base

# Importing the models package registers every table on Base.metadata.
import app.models  # noqa: F401

# revision identifiers, used by Alembic.
revision: str = "0001_initial"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


# Foreign keys that point *into* a hypertable — unsupported by TimescaleDB.
_FKS_INTO_HYPERTABLES = [
    ("articles", "articles_raw_doc_id_fkey"),
    ("articles", "articles_duplicate_of_fkey"),
    ("article_entities", "article_entities_article_id_fkey"),
    ("article_filter_log", "article_filter_log_article_id_fkey"),
    ("article_ai_analysis", "article_ai_analysis_article_id_fkey"),
    ("article_embeddings", "article_embeddings_article_id_fkey"),
    ("alerts", "alerts_article_id_fkey"),
    ("review_actions", "review_actions_article_id_fkey"),
]

# (table, time_column) for each hypertable.
_HYPERTABLES = [
    ("source_crawl_runs", "started_at"),
    ("raw_documents", "fetched_at"),
    ("articles", "scraped_at"),
]


def upgrade() -> None:
    bind = op.get_bind()

    # 1. Extensions — must exist before vector columns / hypertables are created.
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")
    op.execute("CREATE EXTENSION IF NOT EXISTS timescaledb")

    # 2. Create every table, enum, index and foreign key from the ORM metadata.
    Base.metadata.create_all(bind=bind)

    # 3. Drop foreign keys that point into the soon-to-be hypertables.
    for table, constraint in _FKS_INTO_HYPERTABLES:
        op.execute(f"ALTER TABLE {table} DROP CONSTRAINT IF EXISTS {constraint}")

    # 4. Reshape primary keys to include the partition column.
    op.execute("ALTER TABLE source_crawl_runs DROP CONSTRAINT IF EXISTS source_crawl_runs_pkey")
    op.execute("ALTER TABLE source_crawl_runs ADD PRIMARY KEY (id, started_at)")

    op.execute("ALTER TABLE raw_documents DROP CONSTRAINT IF EXISTS raw_documents_pkey")
    op.execute("ALTER TABLE raw_documents ADD PRIMARY KEY (id, fetched_at)")
    # url_hash uniqueness must include the partition column on a hypertable.
    op.execute("ALTER TABLE raw_documents DROP CONSTRAINT IF EXISTS raw_documents_url_hash_key")
    op.execute("DROP INDEX IF EXISTS ix_raw_documents_url_hash")
    op.execute(
        "CREATE UNIQUE INDEX ix_raw_documents_url_hash "
        "ON raw_documents (url_hash, fetched_at)"
    )

    op.execute("ALTER TABLE articles DROP CONSTRAINT IF EXISTS articles_pkey")
    op.execute("ALTER TABLE articles ADD PRIMARY KEY (id, scraped_at)")

    # 5. Convert the three time-series tables into TimescaleDB hypertables.
    for table, time_col in _HYPERTABLES:
        op.execute(
            f"SELECT create_hypertable('{table}', '{time_col}', "
            f"if_not_exists => TRUE, migrate_data => TRUE)"
        )

    # 6. HNSW index for fast approximate cosine search over article embeddings.
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_article_embeddings_hnsw "
        "ON article_embeddings USING hnsw (embedding vector_cosine_ops) "
        "WITH (m = 16, ef_construction = 64)"
    )


def downgrade() -> None:
    bind = op.get_bind()
    # Dropping the tables also drops their hypertable definitions and indexes.
    Base.metadata.drop_all(bind=bind)

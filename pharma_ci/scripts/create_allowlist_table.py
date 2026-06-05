"""Create and seed the global trusted-source allowlist table.

Mirrors ``create_feed_tables.py`` — the table is created with ``create_all``
(idempotent), then seeded with row id=1 if it does not yet exist. The seed
row is enabled, with the curated ``DEFAULT_ALLOWED_PUBLISHERS`` list.

Run with:  python scripts/create_allowlist_table.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import app.models  # noqa: F401  — registers every model on Base.metadata
from app.database import Base, SessionLocal, engine  # noqa: E402
from app.filtering import DEFAULT_ALLOWED_PUBLISHERS  # noqa: E402
from app.models.source_allowlist import SourceAllowlist  # noqa: E402


def create() -> None:
    """Ensure the source_allowlist table exists and is seeded."""
    Base.metadata.create_all(bind=engine, tables=[SourceAllowlist.__table__])
    print("create_allowlist_table: ensured source_allowlist table exists.")

    with SessionLocal() as db:
        row = db.get(SourceAllowlist, 1)
        if row is None:
            db.add(
                SourceAllowlist(
                    id=1,
                    enabled=True,
                    patterns=list(DEFAULT_ALLOWED_PUBLISHERS),
                )
            )
            db.commit()
            print(
                "create_allowlist_table: seeded allowlist row "
                f"(enabled, {len(DEFAULT_ALLOWED_PUBLISHERS)} patterns)."
            )
        else:
            print("create_allowlist_table: allowlist row already exists — left as-is.")


if __name__ == "__main__":
    create()

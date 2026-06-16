"""Slice 2.1 (D10 P068/P069) — create the entity-resolution tables (idempotent).

Creates canonical_entities, entity_symbology, entity_merges, resolution_queue
with checkfirst, so it is safe to re-run in the init chain or by hand.

Run with:  python scripts/create_resolution_tables.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.database import Base, engine  # noqa: E402
from app.models.resolution import (  # noqa: E402
    CanonicalEntity,
    EntityMerge,
    EntitySymbology,
    ResolutionQueueItem,
)


def create() -> None:
    Base.metadata.create_all(
        bind=engine,
        tables=[
            CanonicalEntity.__table__,
            EntitySymbology.__table__,
            EntityMerge.__table__,
            ResolutionQueueItem.__table__,
        ],
        checkfirst=True,
    )
    print(
        "create_resolution_tables: canonical_entities, entity_symbology, "
        "entity_merges, resolution_queue ready."
    )


if __name__ == "__main__":
    create()

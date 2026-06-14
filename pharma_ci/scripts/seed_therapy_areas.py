"""Phase 0 (scaling plan) — seed the 3 default therapy areas (P0-A1 / G1).

The single most upstream prerequisite of the whole program. The init chain
creates the ``therapy_areas`` *table* (via ``create_orphan_tables.py``) but
**nothing seeds the MASH/AUD/ALD rows** — on the owner's machines they exist
only because they were created at runtime through the UI. On a clean
``docker compose up`` the table is empty, so every landscape/registry sync is a
silent no-op and every new FK to ``therapy_areas.key`` is parentless.

This seed fills that gap idempotently. ``ct_gov_query`` is copied **verbatim**
from ``clinicaltrials_landscape.py:38`` (``INDICATION_QUERIES``) so the seeded
query equals the historical code fallback — zero behaviour change.

``ON CONFLICT (key) DO NOTHING`` is the precise idempotency primitive: on a
fresh DB it inserts the 3 rows; on an existing DB it is a no-op and — crucially
— **never clobbers an operator's UI edits** (a disabled AUD, a renamed label, a
tuned query). Same "leave the user's work alone" discipline as
``seed_keyword_rules.py``.

Source of truth: part-0-phase-0.md §P0-A1.

Run with:  python scripts/seed_therapy_areas.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy.dialects.postgresql import insert as pg_insert  # noqa: E402

from app.database import SessionLocal  # noqa: E402
from app.models.therapy_area import TherapyArea  # noqa: E402

# (key, label, ct_gov_query, position) — ct_gov_query verbatim from
# clinicaltrials_landscape.py:38 INDICATION_QUERIES (do not paraphrase).
DEFAULTS = [
    (
        "MASH",
        "MASH (metabolic dysfunction-associated steatohepatitis)",
        'MASH OR NASH OR "metabolic dysfunction-associated steatohepatitis" OR '
        '"nonalcoholic steatohepatitis"',
        0,
    ),
    (
        "AUD",
        "Alcohol Use Disorder",
        '"alcohol use disorder" OR "alcohol dependence" OR "alcohol abuse"',
        1,
    ),
    (
        "ALD",
        "Alcohol-Associated Liver Disease",
        '"alcoholic hepatitis" OR "alcohol-associated liver disease" OR '
        '"alcoholic liver disease"',
        2,
    ),
]


def seed() -> None:
    with SessionLocal() as db:
        for key, label, q, pos in DEFAULTS:
            stmt = (
                pg_insert(TherapyArea.__table__)
                .values(
                    key=key,
                    label=label,
                    ct_gov_query=q,
                    enabled=True,
                    is_default=True,
                    position=pos,
                )
                .on_conflict_do_nothing(index_elements=["key"])
            )
            db.execute(stmt)
        db.commit()
    print(f"seed_therapy_areas: ensured {len(DEFAULTS)} default therapy areas.")


if __name__ == "__main__":
    seed()

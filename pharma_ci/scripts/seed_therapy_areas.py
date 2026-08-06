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

# (key, label, ct_gov_query, position, parent_key, is_default, enabled) — the MASH/AUD/ALD
# ct_gov_query values are verbatim from clinicaltrials_landscape.py:38
# INDICATION_QUERIES (do not paraphrase).
#
# ``parent_key`` is a self-FK to therapy_areas.key, so a parent MUST be listed before
# any child that references it — the loop below inserts sequentially in list order.
#
# ``is_default`` is per-row rather than hardcoded: it selects the fallback feed
# (indications.default_key picks the lowest-position row among is_default=True), so
# only the founding three may carry it. A new indication marked default would quietly
# compete to become the app's fallback feed.
#
# ``enabled`` is per-row for a different reason. This seed runs in the compose init
# chain, so anything listed here goes live on the NEXT DEPLOY of every environment,
# with no operator action. For the founding three that is the intent — they are the
# platform's baseline. For an indication whose curated pack (sources, vocabulary,
# keyword rules) is applied separately, it is not: the feed would appear to clients
# immediately and be empty until someone remembers to load the pack.
#
# So a new family seeds DISABLED. The row still exists — which is the whole point of
# the seed, since it is what makes the registry reproducible from a fresh install —
# but it stays invisible until an operator enables it, deliberately, after applying
# the pack. Enabling is one UPDATE; un-showing a client an empty feed is not.
DEFAULTS = [
    (
        "MASH",
        "MASH (metabolic dysfunction-associated steatohepatitis)",
        'MASH OR NASH OR "metabolic dysfunction-associated steatohepatitis" OR '
        '"nonalcoholic steatohepatitis"',
        0,
        None,
        True,
        True,
    ),
    (
        "AUD",
        "Alcohol Use Disorder",
        '"alcohol use disorder" OR "alcohol dependence" OR "alcohol abuse"',
        1,
        None,
        True,
        True,
    ),
    (
        "ALD",
        "Alcohol-Associated Liver Disease",
        '"alcoholic hepatitis" OR "alcohol-associated liver disease" OR '
        '"alcoholic liver disease"',
        2,
        None,
        True,
        True,
    ),
    # KRAS family. The parent owns discovery (sources + asset keyword rules) and carries
    # NO ct_gov_query of its own — trial landscape belongs to the three tumour children,
    # and a parent query would only double-count their trials. Listed first so the
    # children's parent_key FK resolves.
    (
        "KRAS",
        "KRAS — All",
        None,
        3,
        None,
        False,
        False,   # seeds DISABLED — see the note above
    ),
    (
        "KRAS_PDAC",
        "KRAS — Pancreatic (PDAC)",
        '"pancreatic ductal adenocarcinoma" OR "pancreatic adenocarcinoma" OR PDAC OR '
        '"pancreatic cancer"',
        4,
        "KRAS",
        False,
        False,   # seeds DISABLED — see the note above
    ),
    (
        "KRAS_NSCLC",
        "KRAS — NSCLC",
        '"non-small cell lung cancer" OR "non-small-cell lung cancer" OR NSCLC',
        5,
        "KRAS",
        False,
        False,   # seeds DISABLED — see the note above
    ),
    (
        "KRAS_CRC",
        "KRAS — Colorectal (CRC)",
        '"colorectal cancer" OR "colorectal carcinoma" OR CRC OR colorectal',
        6,
        "KRAS",
        False,
        False,   # seeds DISABLED — see the note above
    ),
]


def seed() -> None:
    with SessionLocal() as db:
        for key, label, q, pos, parent_key, is_default, enabled in DEFAULTS:
            stmt = (
                pg_insert(TherapyArea.__table__)
                .values(
                    key=key,
                    label=label,
                    ct_gov_query=q,
                    enabled=enabled,
                    is_default=is_default,
                    position=pos,
                    parent_key=parent_key,
                )
                .on_conflict_do_nothing(index_elements=["key"])
            )
            db.execute(stmt)
        db.commit()
    print(f"seed_therapy_areas: ensured {len(DEFAULTS)} default therapy areas.")


if __name__ == "__main__":
    seed()

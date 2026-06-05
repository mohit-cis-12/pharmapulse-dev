"""Create the feed_competition_groups table and seed sensible default groups.

The Alert-criteria matrix's 4 Competition Groups become meaningful once each
holds a list of companies. This creates the table (idempotent) and seeds a
starter mapping per feed — only for (feed, group) rows that don't exist yet, so
a user's own edits are never overwritten.

Run with:  python scripts/setup_competition_groups.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import select  # noqa: E402

from app.database import SessionLocal, engine  # noqa: E402
from app.models.feed_config import FeedCompetitionGroup  # noqa: E402

# feed -> {group_no: (name, [companies])}
DEFAULTS: dict[str, dict[int, tuple[str, list[str]]]] = {
    "MASH": {
        1: ("Key MASH competitors", [
            "Madrigal", "Akero", "89bio", "Viking Therapeutics", "Inventiva",
            "GENFIT", "Sagimet", "Galectin",
        ]),
        2: ("Large pharma in MASH", [
            "Novo Nordisk", "Eli Lilly", "Boehringer Ingelheim", "GSK",
            "AstraZeneca", "Roche", "Merck", "Pfizer",
        ]),
        3: ("Emerging / early-stage", [
            "Altimmune", "Corcept", "Hepion", "Terns", "Aligos", "MetaVia",
            "NeuroBo", "Arrowhead", "Alnylam",
        ]),
        4: ("Adjacent / other", [
            "Regeneron", "Ionis", "Gilead", "Zealand", "Innovent",
        ]),
    },
    "AUD": {
        1: ("AUD-focused", [
            "Clearmind", "DemeRx", "Adial", "Tempero Bio", "Solvonis",
            "Imbrium", "Baseline Therapeutics", "BrainsWay",
        ]),
        2: ("Large pharma", ["Novo Nordisk", "Eli Lilly"]),
        3: ("Other", []),
        4: ("Adjacent", []),
    },
    "ALD": {
        1: ("ALD-focused", ["DURECT", "GENFIT", "Alnylam"]),
        2: ("Large pharma", ["Novo Nordisk", "Eli Lilly", "AstraZeneca"]),
        3: ("Other", []),
        4: ("Adjacent", []),
    },
}


def run() -> None:
    # Create the table if it doesn't exist.
    FeedCompetitionGroup.__table__.create(engine, checkfirst=True)

    inserted = 0
    with SessionLocal() as db:
        for feed, groups in DEFAULTS.items():
            for group_no, (name, companies) in groups.items():
                exists = db.execute(
                    select(FeedCompetitionGroup.id).where(
                        FeedCompetitionGroup.feed_key == feed,
                        FeedCompetitionGroup.group_no == group_no,
                    )
                ).scalar_one_or_none()
                if exists is not None:
                    continue
                db.add(FeedCompetitionGroup(
                    feed_key=feed, group_no=group_no, name=name,
                    companies=list(companies),
                ))
                inserted += 1
        db.commit()
    print(f"setup_competition_groups: table ready, seeded {inserted} group(s).")


if __name__ == "__main__":
    run()

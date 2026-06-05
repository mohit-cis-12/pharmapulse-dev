"""Seed the ``priority_rule_weights`` table.

These weights drive the rules half of the hybrid priority score (rules YAML +
LLM signal). Idempotent: uses ``INSERT ... ON CONFLICT (rule_key) DO NOTHING``.

Run with:  python scripts/seed_weights.py
"""
from __future__ import annotations

import sys
from pathlib import Path

# Allow running as a plain script (python scripts/seed_weights.py).
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy.dialects.postgresql import insert as pg_insert  # noqa: E402

from app.database import SessionLocal  # noqa: E402
from app.models.alert import PriorityRuleWeight  # noqa: E402

# (rule_key, weight, description)
# Tuned so HIGH (score >= 75) is reserved for genuine high-impact events.
# Ubiquitous signals (tracked therapy / competitor / US-EU / official / LLM
# confidence) are kept small so routine tracked news lands MEDIUM, not HIGH —
# the impactful event rules (approval / CRL / Phase 3 / big M&A) are what tip an
# article into HIGH. Cutoffs (app/priority.py): High >= 75, Medium >= 45, Low >= 20.
WEIGHTS = [
    ("fda_approval", 45, "FDA approval of a drug or indication"),
    ("crl", 45, "Complete Response Letter issued"),
    ("warning_letter", 40, "FDA warning letter issued"),
    ("form_483", 30, "FDA Form 483 observations issued"),
    ("phase3_success", 35, "Positive Phase 3 trial readout"),
    ("phase3_failure", 35, "Negative Phase 3 trial readout"),
    ("major_ma_over_1b", 40, "M&A or licensing deal over $1B"),
    ("biosimilar_approval", 30, "Biosimilar approval"),
    ("patent_litigation", 22, "Patent litigation or IP dispute"),
    ("manufacturing_expansion", 14, "Manufacturing capacity expansion"),
    ("tracked_competitor", 12, "Event involves a tracked competitor"),
    ("tracked_therapy_area", 10, "Event in a tracked therapy area"),
    ("us_eu_market", 10, "Event affecting the US or EU market"),
    ("official_source", 12, "Originates from an official / regulator source"),
    ("llm_high_confidence", 12, "LLM signalled high competitive relevance"),
    ("duplicate_low_novelty", -25, "Duplicate or low-novelty content"),
    ("blog_opinion_only", -15, "Blog / opinion piece without hard news"),
    ("low_confidence", -20, "Low extraction or analysis confidence"),
]


def seed() -> None:
    """Upsert all priority rule weights (updates existing rows on re-run)."""
    rows = [
        {"rule_key": key, "weight": weight, "description": desc, "is_active": True}
        for key, weight, desc in WEIGHTS
    ]
    with SessionLocal() as db:
        stmt = pg_insert(PriorityRuleWeight).values(rows)
        stmt = stmt.on_conflict_do_update(
            index_elements=["rule_key"],
            set_={"weight": stmt.excluded.weight, "description": stmt.excluded.description},
        )
        db.execute(stmt)
        db.commit()
    print(f"seed_weights: upserted {len(rows)} rule weights.")


if __name__ == "__main__":
    seed()

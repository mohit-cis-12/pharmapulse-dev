"""P1-B5 — link registry therapy_areas to their ontology terms (ops↔knowledge bridge).

Backfills ``therapy_areas.ontology_term_id`` for every enabled indication that resolves to an
``ontology_terms`` (dimension='indication') term, via ``ontology.normalize`` on the key then the
label (synonym-aware). Closes the bridge the rollup helpers (B6) and the UI tree (E7) join across:
registry key → ontology node in one hop.

Idempotent + NON-DESTRUCTIVE: only fills a NULL ``ontology_term_id`` (never overwrites an existing
link — e.g. one set explicitly by the P5 onboarding wizard); a TA with no resolvable term is left
NULL and logged (review, not an error). Respects ``uq_therapy_area_active_ontology_term`` (one active
TA per term) by skipping a term already claimed by another active TA.

Generalizes the plan's "link the legacy 3" (MASH/AUD/ALD) to ALL enabled TAs, so it is also the
one-time bridge for any pre-wizard indication. Works on the SEEDED ontology today (the 3 defaults +
synonyms exist); once the full MONDO ingest (B3) lands, it resolves arbitrary disease names too.

Run with:  python scripts/link_registry_to_mondo.py
"""
from __future__ import annotations

import logging
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import select  # noqa: E402

from app import ontology  # noqa: E402
from app.database import SessionLocal  # noqa: E402
from app.models.therapy_area import TherapyArea  # noqa: E402

logger = logging.getLogger(__name__)


def apply() -> dict:
    db = SessionLocal()
    linked = 0
    unresolved: list[str] = []
    skipped_taken = 0
    try:
        tas = db.execute(select(TherapyArea)).scalars().all()
        # terms already claimed by an active TA (uq_therapy_area_active_ontology_term)
        claimed = {
            t.ontology_term_id for t in tas
            if t.ontology_term_id and (getattr(t, "status", "active") or "active") == "active"
        }
        for ta in tas:
            if ta.ontology_term_id:
                continue   # already linked (wizard or a prior run) — never overwrite
            term = (ontology.normalize(db, ta.key, "indication")
                    or ontology.normalize(db, ta.label or "", "indication"))
            if term is None:
                unresolved.append(ta.key)
                continue
            if term.id in claimed:
                skipped_taken += 1   # another active TA already owns this term
                continue
            ta.ontology_term_id = term.id
            claimed.add(term.id)
            db.add(ta)
            linked += 1
        db.commit()
    finally:
        db.close()
    result = {"linked": linked, "unresolved": unresolved, "skipped_taken": skipped_taken}
    print(f"link_registry_to_mondo: linked={linked} unresolved={unresolved} skipped_taken={skipped_taken}")
    return result


if __name__ == "__main__":
    apply()

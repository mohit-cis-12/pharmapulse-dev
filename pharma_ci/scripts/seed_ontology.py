"""Slice 2.3 (D10 P070 S001/S003) — create + seed the ontology store (idempotent).

Creates ontology_terms / ontology_synonyms / ontology_relations / ontology_xrefs
(checkfirst) and seeds the MVP controlled vocabularies:

* **indication** dimension — the covered therapy areas (MASH/AUD/ALD) plus the
  cardiometabolic/hepatic neighbours (MASLD/Obesity/T2D), a curated TA hierarchy
  (Cardiometabolic / Liver disease / Behavioral health), synonyms (NASH→MASH,
  NAFLD→MASLD, …) and a few MeSH xrefs. MASH sits under *both* Cardiometabolic
  and Liver disease — the multi-parent DAG proof (S003).
* **moa** dimension — every distinct ``landscape_trials.moa_class`` actually in
  the data (the "Other / undisclosed" bucket is skipped) plus curated synonyms
  so "GLP-1 RA" resolves to the incretin class, etc.

Idempotent: every insert is get-or-create keyed on the relevant unique tuple, so
a second run inserts 0. Safe to re-run in the init chain or by hand.

Run with:  python scripts/seed_ontology.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import select  # noqa: E402

from app.database import Base, SessionLocal, engine  # noqa: E402
from app.models.ontology import (  # noqa: E402
    OntologyRelation,
    OntologySynonym,
    OntologyTerm,
    OntologyXref,
)

# ── Indication dimension (S003 hierarchy) ──────────────────────────────────────
# canonical label -> short definition (None where self-evident).
_IND_TERMS: dict[str, str | None] = {
    "MASH": "Metabolic dysfunction-associated steatohepatitis (formerly NASH).",
    "MASLD": "Metabolic dysfunction-associated steatotic liver disease (formerly NAFLD).",
    "ALD": "Alcohol-associated liver disease.",
    "AUD": "Alcohol use disorder.",
    "Obesity": None,
    "T2D": "Type 2 diabetes mellitus.",
}

# parent (TA grouping) -> children. Parents are themselves indication terms; the
# edges are 'is_a'. MASH is intentionally under two parents (the DAG proof).
_IND_PARENTS: dict[str, list[str]] = {
    "Cardiometabolic": ["MASH", "MASLD", "Obesity", "T2D"],
    "Liver disease": ["MASH", "MASLD", "ALD"],
    "Behavioral health": ["AUD"],
}

# canonical label -> synonyms (resolve to the term via normalize()).
_IND_SYNONYMS: dict[str, list[str]] = {
    "MASH": [
        "NASH",
        "nonalcoholic steatohepatitis",
        "metabolic dysfunction-associated steatohepatitis",
    ],
    "MASLD": ["NAFLD", "fatty liver disease"],
    "AUD": ["alcohol use disorder", "alcoholism"],
    "ALD": [
        "alcoholic liver disease",
        "alcohol-associated liver disease",
        "alcoholic hepatitis",
    ],
    "Obesity": ["weight management"],
    "T2D": ["type 2 diabetes", "T2DM"],
}

# canonical label -> (vocab, external_id). Curated standard-vocab mappings.
_IND_XREFS: dict[str, tuple[str, str]] = {
    "MASH": ("MeSH", "D065626"),
    "Obesity": ("MeSH", "D009765"),
    "T2D": ("MeSH", "D003924"),
    "ALD": ("MeSH", "D008108"),
}


def _norm(text: str) -> str:
    return (text or "").strip().lower()


class _Counts:
    def __init__(self) -> None:
        self.terms = 0
        self.synonyms = 0
        self.relations = 0
        self.xrefs = 0
        self.xrefs_skipped = 0   # cross-refs dropped because another term already owns the (vocab, code)


def _get_or_create_term(
    db, counts: _Counts, dimension: str, label: str, definition: str | None = None
) -> OntologyTerm:
    norm = _norm(label)
    term = db.execute(
        select(OntologyTerm).where(
            OntologyTerm.dimension == dimension,
            OntologyTerm.label_norm == norm,
        )
    ).scalars().first()
    if term is not None:
        return term
    term = OntologyTerm(
        dimension=dimension,
        canonical_label=label,
        label_norm=norm,
        definition=definition,
    )
    db.add(term)
    db.flush()
    counts.terms += 1
    return term


def _add_synonym(db, counts: _Counts, term: OntologyTerm, synonym: str) -> None:
    norm = _norm(synonym)
    exists = db.execute(
        select(OntologySynonym.id).where(
            OntologySynonym.term_id == term.id,
            OntologySynonym.synonym_norm == norm,
        )
    ).first()
    if exists is not None:
        return
    db.add(
        OntologySynonym(
            term_id=term.id, synonym=synonym, synonym_norm=norm, type="variant"
        )
    )
    counts.synonyms += 1


def _add_relation(
    db, counts: _Counts, parent: OntologyTerm, child: OntologyTerm, relation: str = "is_a"
) -> None:
    exists = db.execute(
        select(OntologyRelation.id).where(
            OntologyRelation.parent_id == parent.id,
            OntologyRelation.child_id == child.id,
            OntologyRelation.relation == relation,
        )
    ).first()
    if exists is not None:
        return
    db.add(
        OntologyRelation(parent_id=parent.id, child_id=child.id, relation=relation)
    )
    counts.relations += 1


def _add_xref(
    db, counts: _Counts, term: OntologyTerm, vocab: str, external_id: str
) -> None:
    exists = db.execute(
        select(OntologyXref.term_id).where(
            OntologyXref.vocab == vocab,
            OntologyXref.external_id == external_id,
        )
    ).first()
    if exists is not None:
        # the (vocab, external_id) key is globally unique, so a code already owned by ANOTHER term is
        # dropped here. Count cross-term drops (not a no-op re-add of the same term) so the full MONDO
        # ingest can surface how many cross-refs the release asserted but the global key couldn't keep.
        if exists[0] != term.id:
            counts.xrefs_skipped += 1
        return
    db.add(OntologyXref(term_id=term.id, vocab=vocab, external_id=external_id))
    counts.xrefs += 1


def _seed_indications(db, counts: _Counts) -> None:
    terms: dict[str, OntologyTerm] = {}
    for label, definition in _IND_TERMS.items():
        terms[label] = _get_or_create_term(db, counts, "indication", label, definition)
    # Parent TA groupings are indication terms too.
    for parent_label, children in _IND_PARENTS.items():
        parent = _get_or_create_term(db, counts, "indication", parent_label)
        for child_label in children:
            child = terms.get(child_label) or _get_or_create_term(
                db, counts, "indication", child_label
            )
            _add_relation(db, counts, parent, child)
    for label, synonyms in _IND_SYNONYMS.items():
        for syn in synonyms:
            _add_synonym(db, counts, terms[label], syn)
    for label, (vocab, external_id) in _IND_XREFS.items():
        _add_xref(db, counts, terms[label], vocab, external_id)


def _distinct_moa_classes(db) -> list[str]:
    """Distinct non-null landscape_trials.moa_class, minus the catch-all bucket.

    Defensive: if the landscape table doesn't exist yet (init chain ordering) the
    query aborts the txn — roll back and seed no MoA terms (synonyms then no-op).
    """
    try:
        from app.models.intelligence import LandscapeTrial
        from app.moa import MOA_OTHER

        values = {
            v
            for (v,) in db.execute(
                select(LandscapeTrial.moa_class).distinct().where(
                    LandscapeTrial.moa_class.isnot(None)
                )
            )
            if v and v != MOA_OTHER
        }
        return sorted(values)
    except Exception as exc:  # noqa: BLE001 - landscape table optional at seed time
        print(f"seed_ontology: landscape_trials unavailable ({exc}) — skipping MoA terms")
        db.rollback()
        return []


def _seed_moa(db, counts: _Counts) -> None:
    for label in _distinct_moa_classes(db):
        _get_or_create_term(db, counts, "moa", label)

    # Curated synonyms attach to the real moa_class labels (app.moa constants),
    # but only when that class is actually present as a seeded term.
    try:
        from app.moa import MOA_FGF21, MOA_INCRETIN, MOA_THR
    except Exception:  # noqa: BLE001
        return
    moa_synonyms: dict[str, list[str]] = {
        MOA_INCRETIN: ["GLP-1", "GLP-1 RA", "GLP-1 receptor agonist"],
        MOA_THR: ["THR-beta", "thyroid hormone receptor beta", "THR-β"],
        MOA_FGF21: ["FGF21", "FGF-21 analog"],
    }
    for label, synonyms in moa_synonyms.items():
        term = db.execute(
            select(OntologyTerm).where(
                OntologyTerm.dimension == "moa",
                OntologyTerm.label_norm == _norm(label),
            )
        ).scalars().first()
        if term is None:
            continue
        for syn in synonyms:
            _add_synonym(db, counts, term, syn)


def seed() -> None:
    Base.metadata.create_all(
        bind=engine,
        tables=[
            OntologyTerm.__table__,
            OntologySynonym.__table__,
            OntologyRelation.__table__,
            OntologyXref.__table__,
        ],
        checkfirst=True,
    )
    counts = _Counts()
    with SessionLocal() as db:
        _seed_indications(db, counts)
        _seed_moa(db, counts)
        db.commit()
    print(
        "seed_ontology: ontology tables ready; inserted "
        f"{counts.terms} terms, {counts.synonyms} synonyms, "
        f"{counts.relations} relations, {counts.xrefs} xrefs "
        "(existing rows skipped)."
    )


if __name__ == "__main__":
    seed()

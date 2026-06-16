"""P1-B6 follow-up — content tagging rolls a disease SUBTYPE up to its covering tracked indication.

The full MONDO ingest turns former curated synonyms into their own subtype terms (e.g. 'alcoholic
hepatitis' becomes a distinct term under ALD, not a flat ALD synonym). ``indication_keys_for`` — the
enrichment bridge that tags content to registry indications — must therefore ROLL the resolved term UP
to the nearest TRACKED indication, or subtype mentions silently stop tagging their indication. This
builds a throwaway tracked indication bound to a parent term, with a child subtype term beneath it, and
asserts a mention of the subtype tags the parent indication (and an untracked sibling does not).
Self-cleaning ZZ* fixtures; no real-data dependency.

    docker compose -p pharmaci_staging run --rm --no-deps api python tests/test_indication_rollup_tagging.py
"""
from __future__ import annotations

import sys

from sqlalchemy import text

from app import ontology
from app.database import SessionLocal
from app.models.ontology import OntologyRelation, OntologySynonym, OntologyTerm
from app.models.therapy_area import TherapyArea
from app.ontology import _norm

FAILURES: list[str] = []
_TA = "ZZROLLUP"


def check(name: str, cond: bool, detail: str = "") -> None:
    print(f"  [{'PASS' if cond else 'FAIL'}] {name}" + (f"  ({detail})" if detail else ""))
    if not cond:
        FAILURES.append(name)


def _term(db, label: str) -> OntologyTerm:
    t = OntologyTerm(dimension="indication", canonical_label=label, label_norm=_norm(label))
    db.add(t)
    db.flush()
    return t


def main() -> int:
    db = SessionLocal()
    try:
        # tracked indication ZZROLLUP, bound to a PARENT disease term; a CHILD subtype is_a the parent;
        # plus an UNtracked sibling disease (no tracked ancestor).
        parent = _term(db, "ZZ parent disease")
        child = _term(db, "ZZ child subtype")
        sibling = _term(db, "ZZ unrelated disease")
        db.add(OntologySynonym(term_id=child.id, synonym="ZZ subtype synonym",
                               synonym_norm=_norm("ZZ subtype synonym"), type="variant"))
        db.add(OntologyRelation(parent_id=parent.id, child_id=child.id, relation="is_a"))
        db.add(TherapyArea(key=_TA, label="zz rollup", position=889, enabled=True,
                           ontology_term_id=parent.id))
        db.commit()
        ontology.bump_registry_version() if hasattr(ontology, "bump_registry_version") else None

        # the subtype (by canonical label AND by synonym) tags the COVERING tracked indication
        check("subtype label rolls up to the tracked indication",
              ontology.indication_keys_for(db, ["ZZ child subtype"]) == [_TA],
              str(ontology.indication_keys_for(db, ["ZZ child subtype"])))
        check("subtype SYNONYM also rolls up to the tracked indication",
              ontology.indication_keys_for(db, ["ZZ subtype synonym"]) == [_TA], "")
        check("the parent (the indication's own term) tags it too",
              ontology.indication_keys_for(db, ["ZZ parent disease"]) == [_TA], "")
        # an untracked sibling does NOT get tagged with the indication (no tracked ancestor)
        check("an untracked sibling does not roll up to the indication",
              _TA not in ontology.indication_keys_for(db, ["ZZ unrelated disease"]), "")
        # registry_key_for_term: child → tracked key; sibling → None
        check("registry_key_for_term(child) = the tracked key",
              ontology.registry_key_for_term(db, child.id) == _TA, "")
        check("registry_key_for_term(untracked sibling) = None",
              ontology.registry_key_for_term(db, sibling.id) is None, "")
    finally:
        db.execute(text("DELETE FROM therapy_areas WHERE key = :k"), {"k": _TA})
        for lbl in ("ZZ parent disease", "ZZ child subtype", "ZZ unrelated disease"):
            ids = [r[0] for r in db.execute(text(
                "SELECT id FROM ontology_terms WHERE canonical_label = :l"), {"l": lbl}).all()]
            for tid in ids:
                db.execute(text("DELETE FROM ontology_synonyms WHERE term_id = :i"), {"i": str(tid)})
                db.execute(text("DELETE FROM ontology_relations WHERE parent_id = :i OR child_id = :i"),
                           {"i": str(tid)})
            if ids:
                db.execute(text("DELETE FROM ontology_terms WHERE canonical_label = :l"), {"l": lbl})
        db.commit()
        db.close()

    print()
    if FAILURES:
        print(f"RESULT: FAIL ({len(FAILURES)} failing): {', '.join(FAILURES)}")
        return 1
    print("RESULT: PASS — content tagging rolls a disease subtype up to its covering tracked indication "
          "(indication_keys_for + registry_key_for_term); MONDO subtype mentions tag the right "
          "indication, untracked diseases don't (P1-B6 tagging rollup)")
    return 0


if __name__ == "__main__":
    sys.exit(main())

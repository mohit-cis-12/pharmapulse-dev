"""P1-B6 acceptance — ontology rollup helpers (keys_under / keys_for_rollup).

Over a synthetic ontology DAG (a parent disease term with two children, multi-parent-safe) linked to
registry indications, proves: keys_under(parent) = the parent's + descendants' indication keys;
keys_for_rollup(parent_indication) expands to its whole subtree; an unlinked indication rolls up to
just itself. This is the 'my therapeutic area = N child indications' expansion behind the brief/digest
rollups + the class taxonomy. Throwaway ZZ6* terms/relations/indications; self-cleaning.

    docker compose -p pharmaci_staging run --rm --no-deps api python tests/test_ontology_rollup.py
"""
from __future__ import annotations

import sys
import uuid

from sqlalchemy import text

from app.database import SessionLocal
from app.models.ontology import OntologyRelation, OntologyTerm
from app.models.therapy_area import TherapyArea
from app.ontology import keys_for_rollup, keys_under

FAILURES: list[str] = []


def check(name: str, cond: bool, detail: str = "") -> None:
    print(f"  [{'PASS' if cond else 'FAIL'}] {name}" + (f"  ({detail})" if detail else ""))
    if not cond:
        FAILURES.append(name)


def main() -> int:
    db = SessionLocal()
    p_id, c1_id, c2_id = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    try:
        # parent "Liver disease" → children "ZZMASH", "ZZALD"
        db.add_all([
            OntologyTerm(id=p_id, canonical_label="ZZ6 Liver disease", label_norm="zz6 liver disease", dimension="indication"),
            OntologyTerm(id=c1_id, canonical_label="ZZ6 MASH child", label_norm="zz6 mash child", dimension="indication"),
            OntologyTerm(id=c2_id, canonical_label="ZZ6 ALD child", label_norm="zz6 ald child", dimension="indication"),
            OntologyRelation(parent_id=p_id, child_id=c1_id, relation="is_a"),
            OntologyRelation(parent_id=p_id, child_id=c2_id, relation="is_a"),
        ])
        db.flush()
        # registry indications linked to the terms (parent + 2 children + 1 unlinked)
        db.add_all([
            TherapyArea(key="ZZ6PARENT", label="p", position=901, enabled=False, ontology_term_id=p_id),
            TherapyArea(key="ZZ6C1", label="c1", position=902, enabled=False, ontology_term_id=c1_id),
            TherapyArea(key="ZZ6C2", label="c2", position=903, enabled=False, ontology_term_id=c2_id),
            TherapyArea(key="ZZ6SOLO", label="solo", position=904, enabled=False),  # no ontology link
        ])
        db.commit()

        under = keys_under(db, p_id)
        check("keys_under(parent) = parent + both children",
              under == {"ZZ6PARENT", "ZZ6C1", "ZZ6C2"}, str(under))
        check("keys_under(child) = just that child (leaf)", keys_under(db, c1_id) == {"ZZ6C1"}, str(keys_under(db, c1_id)))

        rollup = keys_for_rollup(db, "ZZ6PARENT")
        check("keys_for_rollup(parent indication) = its whole subtree",
              rollup == {"ZZ6PARENT", "ZZ6C1", "ZZ6C2"}, str(rollup))
        check("keys_for_rollup(leaf indication) = itself",
              keys_for_rollup(db, "ZZ6C1") == {"ZZ6C1"}, str(keys_for_rollup(db, "ZZ6C1")))
        check("keys_for_rollup(unlinked indication) = itself only",
              keys_for_rollup(db, "ZZ6SOLO") == {"ZZ6SOLO"}, str(keys_for_rollup(db, "ZZ6SOLO")))
    finally:
        db.execute(text("DELETE FROM therapy_areas WHERE key LIKE 'ZZ6%'"))
        db.execute(text("DELETE FROM ontology_relations WHERE parent_id = :p"), {"p": p_id})
        db.execute(text("DELETE FROM ontology_terms WHERE id IN (:a,:b,:c)"),
                   {"a": p_id, "b": c1_id, "c": c2_id})
        db.commit()
        db.close()

    print()
    if FAILURES:
        print(f"RESULT: FAIL ({len(FAILURES)} failing): {', '.join(FAILURES)}")
        return 1
    print("RESULT: PASS — ontology rollup: keys_under (term subtree → indication keys) + "
          "keys_for_rollup (indication → its disease-subtree, unlinked → itself) (P1-B6)")
    return 0


if __name__ == "__main__":
    sys.exit(main())

"""P3-A6 acceptance — config-template class inference from an indication's ontology position.

Over a synthetic ontology DAG (class term → subclass → leaf disease) with a config-template bound to
the CLASS term, config_template_class_for(leaf) resolves to that class (nearest self-or-ancestor bound
to a template); a term with no bound ancestor → None; the term itself being bound wins over ancestors.
class_for_indication threads through the registry ontology link. Throwaway ZZA6* terms/templates/feed;
self-cleaning.

    docker compose -p pharmaci_staging run --rm --no-deps api python tests/test_class_taxonomy.py
"""
from __future__ import annotations

import sys
import uuid

from sqlalchemy import text

from app.class_taxonomy import class_for_indication, config_template_class_for
from app.database import SessionLocal
from app.models.config_template import ConfigTemplate
from app.models.ontology import OntologyRelation, OntologyTerm
from app.models.therapy_area import TherapyArea

FAILURES: list[str] = []
_CLS = "ZZA6-liver-class"


def check(name: str, cond: bool, detail: str = "") -> None:
    print(f"  [{'PASS' if cond else 'FAIL'}] {name}" + (f"  ({detail})" if detail else ""))
    if not cond:
        FAILURES.append(name)


def main() -> int:
    db = SessionLocal()
    cls_id, sub_id, leaf_id, orphan_id = uuid.uuid4(), uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    try:
        # class "Liver disease" → "Steatotic" → leaf "ZZ-NASH-variant"; + an orphan term
        db.add_all([
            OntologyTerm(id=cls_id, canonical_label="ZZA6 Liver disease", label_norm="zza6 liver disease", dimension="indication"),
            OntologyTerm(id=sub_id, canonical_label="ZZA6 Steatotic", label_norm="zza6 steatotic", dimension="indication"),
            OntologyTerm(id=leaf_id, canonical_label="ZZA6 NASH variant", label_norm="zza6 nash variant", dimension="indication"),
            OntologyTerm(id=orphan_id, canonical_label="ZZA6 Orphan", label_norm="zza6 orphan", dimension="indication"),
            OntologyRelation(parent_id=cls_id, child_id=sub_id, relation="is_a"),
            OntologyRelation(parent_id=sub_id, child_id=leaf_id, relation="is_a"),
        ])
        db.flush()
        # a config-template CLASS bound to the "Liver disease" term
        db.add(ConfigTemplate(class_key=_CLS, label="ZZA6 liver class", ontology_term_id=cls_id, payload={}))
        db.add(TherapyArea(key="ZZA6FEED", label="feed", position=880, enabled=False, ontology_term_id=leaf_id))
        db.commit()

        check("leaf term inherits the nearest ancestor class",
              config_template_class_for(db, leaf_id) == _CLS, str(config_template_class_for(db, leaf_id)))
        check("subclass term inherits the class too",
              config_template_class_for(db, sub_id) == _CLS, "")
        check("the class term itself resolves to its own class",
              config_template_class_for(db, cls_id) == _CLS, "")
        check("an orphan term (no bound ancestor) → None",
              config_template_class_for(db, orphan_id) is None, str(config_template_class_for(db, orphan_id)))
        check("class_for_indication threads via the registry ontology link",
              class_for_indication(db, "ZZA6FEED") == _CLS, str(class_for_indication(db, "ZZA6FEED")))
        check("class_for_indication on an unlinked feed → None",
              class_for_indication(db, "ZZNONEXIST_A6") is None, "")
    finally:
        db.execute(text("DELETE FROM therapy_areas WHERE key = 'ZZA6FEED'"))
        db.execute(text("DELETE FROM config_templates WHERE class_key = :c"), {"c": _CLS})
        db.execute(text("DELETE FROM ontology_relations WHERE parent_id IN (:a,:b)"), {"a": cls_id, "b": sub_id})
        db.execute(text("DELETE FROM ontology_terms WHERE id IN (:a,:b,:c,:d)"),
                   {"a": cls_id, "b": sub_id, "c": leaf_id, "d": orphan_id})
        db.commit()
        db.close()

    print()
    if FAILURES:
        print(f"RESULT: FAIL ({len(FAILURES)} failing): {', '.join(FAILURES)}")
        return 1
    print("RESULT: PASS — class taxonomy: an indication inherits the nearest ancestor class bound to a "
          "config template (self wins, orphan → None) (P3-A6)")
    return 0


if __name__ == "__main__":
    sys.exit(main())

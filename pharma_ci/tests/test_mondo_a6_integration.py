"""P1-B6 / P3-A6 integration — class taxonomy + rollup over an INGESTED MONDO ontology.

The unit tests for A6 (test_class_taxonomy) and B6 (test_ontology_rollup) build synthetic ontology
in-test; this proves the same helpers work over an ontology produced by the REAL ingest mechanism
(ingest_mondo on the test-namespaced fixture, MONDO:9990xxx). Binds a config-template class to the
'liver disease' fixture term + a feed to the multi-parent steatohepatitis leaf under it, then verifies
config_template_class_for walks the ingested DAG to the class, class_for_indication threads the registry
link, and keys_under/keys_for_rollup return the registry feed. This is the closest to the real
MONDO-driven A6/B6 behaviour without the 30k-term release. Self-cleaning (fixture terms + throwaways).

    docker compose -p pharmaci_staging run --rm --no-deps api python tests/test_mondo_a6_integration.py
"""
from __future__ import annotations

import sys
from pathlib import Path

from sqlalchemy import select, text

from app.class_taxonomy import class_for_indication, config_template_class_for
from app.database import SessionLocal
from app.models.ontology import OntologyTerm, OntologyXref
from app.models.config_template import ConfigTemplate
from app.models.therapy_area import TherapyArea
from app.ontology import keys_for_rollup, keys_under
from scripts.ingest_mondo import ingest

FAILURES: list[str] = []
_FIXTURE = Path(__file__).resolve().parent.parent / "data" / "mondo" / "mondo-fixture.json"
_IDS = [f"MONDO:999000{n}" for n in range(1, 7)]
_CLS, _FEED = "ZZMI-liver-class", "ZZMIFEED"


def check(name: str, cond: bool, detail: str = "") -> None:
    print(f"  [{'PASS' if cond else 'FAIL'}] {name}" + (f"  ({detail})" if detail else ""))
    if not cond:
        FAILURES.append(name)


def _term(db, mid):
    return db.execute(
        select(OntologyTerm).join(OntologyXref, OntologyXref.term_id == OntologyTerm.id)
        .where(OntologyXref.vocab == "MONDO", OntologyXref.external_id == mid)
    ).scalars().first()


def main() -> int:
    db = SessionLocal()
    try:
        try:
            ingest(_FIXTURE, db)
            liver = _term(db, "MONDO:9990003")   # ZZ liver disease (a class)
            steat = _term(db, "MONDO:9990004")   # steatohepatitis leaf (under metabolic + liver)
            check("fixture ingested with the class + leaf terms", liver is not None and steat is not None, "")
            if not (liver and steat):
                raise RuntimeError("fixture terms missing")

            # bind a config class to the liver term; link a feed to the leaf beneath it
            db.add(ConfigTemplate(class_key=_CLS, label="ZZMI liver class", ontology_term_id=liver.id, payload={}))
            db.add(TherapyArea(key=_FEED, label="zz mi feed", position=859, enabled=False,
                               ontology_term_id=steat.id))
            db.commit()

            # A6 over the INGESTED DAG: leaf → nearest ancestor class
            check("config_template_class_for walks the ingested DAG leaf→liver→class",
                  config_template_class_for(db, steat.id) == _CLS,
                  str(config_template_class_for(db, steat.id)))
            check("class_for_indication threads the registry ontology link → class",
                  class_for_indication(db, _FEED) == _CLS, "")

            # B6 over the ingested DAG: the feed is under the liver subtree
            under = keys_under(db, liver.id)
            check("keys_under(liver class term) includes the feed beneath it", _FEED in under, str(under))
            check("keys_for_rollup(feed) returns at least itself", _FEED in keys_for_rollup(db, _FEED), "")
        finally:
            db.rollback()
            db.execute(text("DELETE FROM therapy_areas WHERE key = :k"), {"k": _FEED})
            db.execute(text("DELETE FROM config_templates WHERE class_key = :c"), {"c": _CLS})
            ids = [t.id for t in [_term(db, m) for m in _IDS] if t is not None]
            if ids:
                for tbl, col in [("ontology_synonyms", "term_id"), ("ontology_xrefs", "term_id"),
                                 ("ontology_relations", "parent_id"), ("ontology_relations", "child_id")]:
                    db.execute(text(f"DELETE FROM {tbl} WHERE {col} = ANY(CAST(:ids AS uuid[]))"),
                               {"ids": [str(i) for i in ids]})
                db.execute(text("DELETE FROM ontology_terms WHERE id = ANY(CAST(:ids AS uuid[]))"),
                           {"ids": [str(i) for i in ids]})
            db.commit()
    finally:
        db.close()

    print()
    if FAILURES:
        print(f"RESULT: FAIL ({len(FAILURES)} failing): {', '.join(FAILURES)}")
        return 1
    print("RESULT: PASS — A6 class taxonomy + B6 rollup work over a REAL-ingested MONDO ontology "
          "(leaf→ancestor class inference + subtree rollup); confirms they activate the moment the full "
          "MONDO release is ingested (P1-B6 / P3-A6 integration)")
    return 0


if __name__ == "__main__":
    sys.exit(main())

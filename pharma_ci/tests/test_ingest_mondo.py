"""P1-B3/B4 acceptance — the MONDO ingest mechanism (scripts/ingest_mondo.py) + xrefs_for.

Ingests the real-FORMAT, TEST-namespaced fixture (data/mondo/mondo-fixture.json — MONDO:9990xxx ids)
and proves the mechanism without the heavy full-data load: terms get-or-created keyed on the MONDO
identity xref; multi-parent is_a DAG; hasExact/hasRelated synonyms; MeSH/DOID/ICD11 xrefs with an
UNMAPPED vocab (SCTID) correctly ignored; deprecated → status='obsolete'; idempotent re-ingest;
synonym resolution via ontology.normalize; ancestry via ontology.ancestors; xrefs_for (B4). Fully
self-cleaning (deletes the 9990xxx terms + their synonyms/relations/xrefs), so the live ontology
is untouched. The full-data ingest of a real MONDO release is a separate, documented data op.

    docker compose -p pharmaci_staging run --rm --no-deps api python tests/test_ingest_mondo.py
"""
from __future__ import annotations

import sys
from pathlib import Path

from sqlalchemy import select, text

from app import ontology
from app.database import SessionLocal
from app.models.ontology import OntologyTerm, OntologyXref
from scripts.ingest_mondo import ingest

FAILURES: list[str] = []
_FIXTURE = Path(__file__).resolve().parent.parent / "data" / "mondo" / "mondo-fixture.json"
_IDS = [f"MONDO:999000{n}" for n in range(1, 7)]   # 9990001..9990006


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
            c1 = ingest(_FIXTURE, db)
            check("ingest created the 6 fixture terms (get-or-create on MONDO id)", c1.terms == 6,
                  f"terms+{c1.terms}")

            t_steat = _term(db, "MONDO:9990004")   # ZZ metabolic steatohepatitis (multi-parent leaf)
            t_metab = _term(db, "MONDO:9990002")
            t_liver = _term(db, "MONDO:9990003")
            t_obsolete = _term(db, "MONDO:9990006")
            check("each term carries its MONDO identity xref", all(
                _term(db, m) is not None for m in _IDS), "")

            # multi-parent DAG
            anc = {a.canonical_label for a in ontology.ancestors(db, t_steat.id)} if t_steat else set()
            check("multi-parent is_a: steatohepatitis has BOTH metabolic + liver disease as ancestors",
                  {"ZZ metabolic disease", "ZZ liver disease"} <= anc, str(sorted(anc)))

            # synonyms → resolution
            resolved = ontology.normalize(db, "ZZMASH", "indication")
            check("synonym ingested + resolvable: normalize('ZZMASH') → the steatohepatitis term",
                  resolved is not None and t_steat is not None and resolved.id == t_steat.id, "")

            # xrefs (B4): mapped vocabs kept (just the code), unmapped (SCTID) ignored
            mesh = ontology.xrefs_for(db, t_steat.id, "MeSH") if t_steat else []
            doid = ontology.xrefs_for(db, t_steat.id, "DOID") if t_steat else []
            allx = ontology.xrefs_for(db, t_steat.id) if t_steat else []
            check("xrefs_for(MeSH) returns the code (prefix stripped)", mesh == ["ZZ065626"], str(mesh))
            check("xrefs_for(DOID) populated", doid == ["ZZ080208"], str(doid))
            check("unmapped vocab (SCTID) was IGNORED; MONDO identity xref present",
                  "12345" not in allx and "MONDO:9990004" in allx, str(allx))

            # obsoletion
            check("deprecated class → status='obsolete'",
                  t_obsolete is not None and t_obsolete.status == "obsolete",
                  getattr(t_obsolete, "status", None))

            # idempotent re-ingest
            c2 = ingest(_FIXTURE, db)
            check("re-ingest is idempotent (0 new terms / synonyms / relations / xrefs)",
                  c2.terms == 0 and c2.synonyms == 0 and c2.relations == 0 and c2.xrefs == 0,
                  f"terms+{c2.terms} syn+{c2.synonyms} rel+{c2.relations} xref+{c2.xrefs}")
        finally:
            # self-clean: drop the fixture terms + everything hanging off them
            db.rollback()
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
    print("RESULT: PASS — ingest_mondo parses OBO-Graph-JSON: get-or-create on MONDO id, multi-parent "
          "DAG, synonyms (resolvable), MeSH/DOID/ICD11 xrefs (unmapped ignored), obsoletion, idempotent; "
          "xrefs_for (B4) returns codes. Full-data ingest is a separate documented op (P1-B3/B4 mechanism)")
    return 0


if __name__ == "__main__":
    sys.exit(main())

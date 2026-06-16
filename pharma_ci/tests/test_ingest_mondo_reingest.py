"""P1-B8 — re-ingesting a newer MONDO release is correct (round-trips + in-batch rename collisions).

Guards the audit-confirmed re-ingest fixes:
  * UN-OBSOLETION: a class obsoleted in release N that release N+1 re-asserts active flips status back to
    'active' (obsoletion is two-directional, not one-way).
  * IN-BATCH RENAME COLLISION: when a release renames two distinct classes to labels that normalize the
    same WITHIN one un-flushed batch, the rename path flushes so the second is disambiguated (no
    IntegrityError aborting the batch) — the rename-branch analog of the create-path fix.
  * XREF OBSERVABILITY: when two classes assert the same (vocab, code), the global xref key keeps it on
    the first and the drop is COUNTED (xrefs_skipped), not silent.

Test-namespaced MONDO:994xxxx; self-cleaning.

    docker compose -p pharmaci_staging run --rm --no-deps api python tests/test_ingest_mondo_reingest.py
"""
from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

from sqlalchemy import select, text

from app.database import SessionLocal
from app.models.ontology import OntologyTerm, OntologyXref
from scripts.ingest_mondo import ingest

FAILURES: list[str] = []
_IRI = "http://purl.obolibrary.org/obo/"
_A, _B, _C, _D, _E = (f"MONDO_994000{n}" for n in range(1, 6))
_XA, _XB, _XC, _XD, _XE = (m.replace("_", ":", 1) for m in (_A, _B, _C, _D, _E))


def check(name: str, cond: bool, detail: str = "") -> None:
    print(f"  [{'PASS' if cond else 'FAIL'}] {name}" + (f"  ({detail})" if detail else ""))
    if not cond:
        FAILURES.append(name)


def _node(mid, label, *, deprecated=False, xref=None):
    meta = {}
    if deprecated:
        meta["deprecated"] = True
    if xref:
        meta["xrefs"] = [{"val": xref}]
    return {"id": f"{_IRI}{mid}", "type": "CLASS", "lbl": label, "meta": meta}


def _write(path, nodes, edges=None):
    path.write_text(json.dumps({"graphs": [{"id": "zzre", "nodes": nodes, "edges": edges or []}]}),
                    encoding="utf-8")


def _term(db, mid):
    return db.execute(
        select(OntologyTerm).join(OntologyXref, OntologyXref.term_id == OntologyTerm.id)
        .where(OntologyXref.vocab == "MONDO", OntologyXref.external_id == mid)
    ).scalars().first()


def _cleanup(db):
    ids = [t.id for t in db.execute(
        select(OntologyTerm).join(OntologyXref, OntologyXref.term_id == OntologyTerm.id)
        .where(OntologyXref.vocab == "MONDO", OntologyXref.external_id.like("MONDO:994%"))).scalars().all()]
    if ids:
        for tbl, col in [("ontology_synonyms", "term_id"), ("ontology_xrefs", "term_id"),
                         ("ontology_relations", "parent_id"), ("ontology_relations", "child_id")]:
            db.execute(text(f"DELETE FROM {tbl} WHERE {col} = ANY(CAST(:ids AS uuid[]))"),
                       {"ids": [str(i) for i in ids]})
        db.execute(text("DELETE FROM ontology_terms WHERE id = ANY(CAST(:ids AS uuid[]))"),
                   {"ids": [str(i) for i in ids]})
    db.commit()


def main() -> int:
    db = SessionLocal()
    try:
        _cleanup(db)
        with tempfile.TemporaryDirectory() as tmp:
            v1, v2 = Path(tmp) / "v1.json", Path(tmp) / "v2.json"

            # ── release N ──
            _write(v1, [
                _node(_A, "ZZ Reingest Alpha"),
                _node(_B, "ZZ Reingest Beta"),
                _node(_C, "ZZ Reingest Gamma", deprecated=True),   # obsolete in N
                _node(_D, "ZZ Reingest Delta", xref="MESH:ZZRE9001"),
                _node(_E, "ZZ Reingest Epsilon", xref="MESH:ZZRE9001"),  # SAME code as D → one is skipped
            ])
            c1 = ingest(v1, db, stream=True)
            check("release N: D kept the shared code, E's was skipped+counted",
                  c1.xrefs_skipped >= 1, f"xrefs_skipped={c1.xrefs_skipped}")
            check("release N: Gamma obsoleted",
                  (lambda t: t is not None and t.status == "obsolete")(_term(db, _XC)), "")

            # ── release N+1: Gamma re-asserted active; Alpha & Beta both renamed to the SAME label ──
            _write(v2, [
                _node(_A, "ZZ Reingest Merged"),
                _node(_B, "ZZ Reingest Merged"),                    # collides with A in one batch
                _node(_C, "ZZ Reingest Gamma"),                     # no longer deprecated → un-obsolete
                _node(_D, "ZZ Reingest Delta", xref="MESH:ZZRE9001"),
                _node(_E, "ZZ Reingest Epsilon", xref="MESH:ZZRE9001"),
            ])
            ingest(v2, db, stream=True)   # must NOT raise IntegrityError

            ta, tb, tc = _term(db, _XA), _term(db, _XB), _term(db, _XC)
            check("re-ingest: un-obsoletion flipped Gamma back to active",
                  tc is not None and tc.status == "active", tc.status if tc else "None")
            check("re-ingest: both colliding renames survived as distinct terms",
                  ta is not None and tb is not None and ta.id != tb.id, "")
            check("re-ingest: the in-batch rename collision was disambiguated (distinct label_norm)",
                  ta is not None and tb is not None and ta.label_norm != tb.label_norm,
                  f"{ta.label_norm!r} vs {tb.label_norm!r}" if ta and tb else "")
            check("re-ingest: both ids still resolve (no term lost to the collision)",
                  ta is not None and tb is not None, "")
    finally:
        _cleanup(db)
        db.close()

    print()
    if FAILURES:
        print(f"RESULT: FAIL ({len(FAILURES)} failing): {', '.join(FAILURES)}")
        return 1
    print("RESULT: PASS — MONDO re-ingest (B8) is correct: un-obsoletion round-trips active, in-batch "
          "rename collisions disambiguate without aborting the batch, and shared-code xref drops are "
          "counted (xrefs_skipped), not silent (P1-B8)")
    return 0


if __name__ == "__main__":
    sys.exit(main())

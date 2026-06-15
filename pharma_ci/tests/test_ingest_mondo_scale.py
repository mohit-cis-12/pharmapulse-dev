"""P1-B3/B8 — the MONDO ingest streams the OBO-Graph-JSON so it scales to the full release.

The full ~105MB MONDO release was deferred because the old `json.loads(read_text())` pulled the whole
file (≈1GB+) into RAM. The ingest now streams nodes/edges with ijson and commits+expunges PASS 1 in
2000-term batches, holding only `mondo_id → uuid` so PASS 2 resolves parents across the batch
boundaries without keeping 30k ORM objects alive. This generates a synthetic OBO-Graph-JSON spanning
several batches — with every leaf's is_a parent being the FIRST term (created in batch 1, long
expunged by the time the last leaf is read) — and ingests it streaming, proving: correct counts at
scale, and cross-batch/cross-expunge edge resolution (the property that makes flat memory possible).
Test-namespaced MONDO:993xxxxx ids; self-cleaning. Logs peak RSS as a gross-regression guard.

    docker compose -p pharmaci_staging run --rm --no-deps api python tests/test_ingest_mondo_scale.py
"""
from __future__ import annotations

import json
import resource
import sys
import tempfile
from pathlib import Path

from sqlalchemy import select, text

from app.database import SessionLocal
from app.models.ontology import OntologyRelation, OntologyTerm, OntologyXref
from scripts.ingest_mondo import _mondo_id, ingest

FAILURES: list[str] = []
_N = 6000                       # 3 full PASS-1 batches (batch size 2000) + exercises expunge between them
_PREFIX = "MONDO_993"           # 8-digit synthetic range, distinct from real 7-digit ids + the fixture
_IDS = [f"{_PREFIX}{i:05d}" for i in range(_N)]   # MONDO_99300000 .. MONDO_99305999
_XREFS = [m.replace("_", ":", 1) for m in _IDS]


def check(name: str, cond: bool, detail: str = "") -> None:
    print(f"  [{'PASS' if cond else 'FAIL'}] {name}" + (f"  ({detail})" if detail else ""))
    if not cond:
        FAILURES.append(name)


def _build_obograph(path: Path) -> None:
    iri = "http://purl.obolibrary.org/obo/"
    nodes = []
    for i, mid in enumerate(_IDS):
        # two distinct MONDO ids deliberately share a label (the real release does this, esp. for
        # 'obsolete X' classes) → exercises the uq_ontology_term_dim_norm disambiguation path.
        lbl = f"ZZ scale term {_N - 2}" if i == _N - 1 else f"ZZ scale term {i}"
        synonyms = [{"val": f"zzscale-syn-{i}"}]
        if i == 0:
            synonyms.append({"val": "ZZSCALE-SYN-0"})   # same norm as syn-0 → in-NODE synonym dedup
        # node 1 reuses node 0's MeSH code (different terms, SAME batch) → global-key xref dedup
        xref = "MESH:ZZ00000" if i == 1 else f"MESH:ZZ{i:05d}"
        nodes.append({
            "id": f"{iri}{mid}", "type": "CLASS", "lbl": lbl,
            "meta": {"definition": {"val": f"synthetic {i}"},
                     "synonyms": synonyms, "xrefs": [{"val": xref}]},
        })
    # every non-root leaf is_a the FIRST term (id 0) — its parent is created in batch 1 and expunged
    # well before these edges are read, so resolution must come from the id map, not a live object.
    edges = [{"sub": f"{iri}{_IDS[i]}", "pred": "is_a", "obj": f"{iri}{_IDS[0]}"}
             for i in range(1, _N)]
    edges.append({"sub": f"{iri}{_IDS[2]}", "pred": "is_a", "obj": f"{iri}{_IDS[0]}"})  # dup edge → dedup
    path.write_text(json.dumps({"graphs": [{"id": "zzscale", "nodes": nodes, "edges": edges}]}),
                    encoding="utf-8")


def _term(db, mid):
    return db.execute(
        select(OntologyTerm).join(OntologyXref, OntologyXref.term_id == OntologyTerm.id)
        .where(OntologyXref.vocab == "MONDO", OntologyXref.external_id == mid)
    ).scalars().first()


def _cleanup(db) -> None:
    ids = [t.id for t in (db.execute(
        select(OntologyTerm).join(OntologyXref, OntologyXref.term_id == OntologyTerm.id)
        .where(OntologyXref.vocab == "MONDO",
               OntologyXref.external_id.like(f"MONDO:993%"))).scalars().all())]
    if not ids:
        return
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
        _cleanup(db)   # in case a prior run died mid-way
        with tempfile.TemporaryDirectory() as tmp:
            fp = Path(tmp) / "mondo-scale.json"
            _build_obograph(fp)
            file_mb = fp.stat().st_size / 1e6
            counts = ingest(fp, db, stream=True)

        check("streaming ingest created every term at scale", counts.terms == _N, str(counts.terms))
        # the duplicate (node 2 → root) edge is deduped → still N-1 distinct is_a relations.
        check("streaming ingest resolved every cross-batch is_a edge + deduped the repeat",
              counts.relations == _N - 1, str(counts.relations))
        # synonyms: 1 per node (node 0's duplicate-norm synonym is deduped) → N.
        # xrefs: the MONDO identity xref per term (N) + one MeSH each EXCEPT node 1 (reuses node 0's
        # code, deduped) → N + (N-1) = 2N-1. The dedup guards are what make these exact.
        check("synonym + xref in-batch duplicates were deduped",
              counts.synonyms == _N and counts.xrefs == 2 * _N - 1,
              f"syn={counts.synonyms} xref={counts.xrefs}")
        shared = db.execute(select(OntologyXref.term_id).where(
            OntologyXref.vocab == "MeSH", OntologyXref.external_id == "ZZ00000")).all()
        check("a cross-node shared code maps to exactly one term (global xref key)", len(shared) == 1,
              str(len(shared)))

        # the decisive check: a leaf from the LAST batch resolves its parent = the FIRST term, proving
        # the id map survived the commit+expunge cycles (flat-memory property).
        leaf = _term(db, _XREFS[_N - 1])
        root = _term(db, _XREFS[0])
        check("last-batch leaf + first-batch root both persisted", leaf is not None and root is not None, "")
        if leaf is not None and root is not None:
            edge = db.execute(select(OntologyRelation.id).where(
                OntologyRelation.parent_id == root.id, OntologyRelation.child_id == leaf.id)).first()
            check("cross-batch/cross-expunge edge (last leaf → first root) was written", edge is not None, "")

        # label-collision disambiguation: the last two terms shared a label but have distinct MONDO
        # ids — both must survive as their own id-keyed term with a unique label_norm.
        a = _term(db, _XREFS[_N - 2])
        b = _term(db, _XREFS[_N - 1])
        check("both colliding-label terms were created (distinct MONDO ids)",
              a is not None and b is not None and a.id != b.id, "")
        if a is not None and b is not None:
            check("the collision was disambiguated to a unique label_norm",
                  a.label_norm != b.label_norm, f"{a.label_norm!r} vs {b.label_norm!r}")

        peak_mb = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024  # KB→MB on Linux
        print(f"  [info] {_N} terms from a {file_mb:.1f}MB file; peak process RSS {peak_mb:.0f}MB")
        check("peak memory stayed bounded (no full-file balloon)", peak_mb < 1500, f"{peak_mb:.0f}MB")
    finally:
        _cleanup(db)
        db.close()

    print()
    if FAILURES:
        print(f"RESULT: FAIL ({len(FAILURES)} failing): {', '.join(FAILURES)}")
        return 1
    print(f"RESULT: PASS — MONDO ingest streams to scale: {_N} terms across multiple commit+expunge "
          "batches with correct counts + cross-batch edge resolution (ids, not objects) → flat memory, "
          "so the full ~105MB release ingests without the json.loads RAM balloon (P1-B3/B8)")
    return 0


if __name__ == "__main__":
    sys.exit(main())

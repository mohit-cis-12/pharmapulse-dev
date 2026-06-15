"""P1-B3 — MONDO ontology ingestion (idempotent, OBO-Graph-JSON).

Loads a vendored MONDO subset (OBO Graph JSON — the format at
https://purl.obolibrary.org/obo/mondo.json) into ontology_terms / _synonyms / _relations / _xrefs,
get-or-create KEYED ON THE MONDO ID (the stable identifier — labels can change across releases),
mirroring seed_ontology.py's discipline. Turns the 6-term seed into the live disease graph that
rollups (B6) and P5 onboarding resolution read.

Two passes so edges never dangle: (1) upsert every CLASS node (term + MONDO identity xref +
synonyms + MeSH/ICD11/DOID/UMLS xrefs), indexing by MONDO id; (2) add the is_a edges (parent
resolved by MONDO id). Idempotent: get-or-create on the MONDO xref means a re-ingest (a new MONDO
release, B8) inserts only the delta; a renamed term (same id, new label) updates the label in place
so FKs survive. Obsoleted MONDO classes are marked status='obsolete' (no delete; B8 obsoletion).

Reuses seed_ontology's _add_synonym/_add_relation/_add_xref. NOT wired into the bring-up chain — the
full-data ingest is a DELIBERATE, reviewed data op (run after vendoring a release per B1), not a
boot step. Run with:

    python scripts/ingest_mondo.py pharma_ci/data/mondo/<release>.json
    python scripts/ingest_mondo.py            # defaults to the fixture (mechanism smoke-test)
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import select  # noqa: E402

from app.database import SessionLocal  # noqa: E402
from app.models.ontology import OntologyTerm, OntologyXref  # noqa: E402
from app.ontology import _norm  # noqa: E402
from scripts.seed_ontology import _Counts, _add_relation, _add_synonym, _add_xref  # noqa: E402

_DIMENSION = "indication"
_FIXTURE = Path(__file__).resolve().parent.parent / "data" / "mondo" / "mondo-fixture.json"
# OBO xref prefix → our canonical vocab string (OntologyXref.vocab). Others (SCTID, NCIT…) ignored.
_VOCAB_MAP = {"MESH": "MeSH", "ICD11": "ICD11", "ICD10": "ICD10", "DOID": "DOID",
              "UMLS": "UMLS", "UMLS_CUI": "UMLS"}
# is_a / subClassOf predicates as they appear in OBO Graph JSON edges.
_ISA_PREDS = {"is_a", "rdfs:subClassOf", "subClassOf",
              "http://www.w3.org/2000/01/rdf-schema#subClassOf"}


def _mondo_id(iri: str) -> str | None:
    """``http://purl.obolibrary.org/obo/MONDO_0005148`` → ``MONDO:0005148`` (None if not MONDO)."""
    frag = (iri or "").rsplit("/", 1)[-1]
    if frag.startswith("MONDO_"):
        return frag.replace("_", ":", 1)
    if frag.startswith("MONDO:"):
        return frag
    return None


def _get_or_create_by_mondo(db, counts: _Counts, mondo_id: str, label: str | None,
                            definition: str | None):
    """Get-or-create an indication term keyed on its MONDO identity xref (idempotent across
    releases). Updates the label in place if MONDO renamed it (same id). Returns the term."""
    term = db.execute(
        select(OntologyTerm)
        .join(OntologyXref, OntologyXref.term_id == OntologyTerm.id)
        .where(OntologyXref.vocab == "MONDO", OntologyXref.external_id == mondo_id,
               OntologyTerm.dimension == _DIMENSION)
    ).scalars().first()
    if term is not None:
        if label and term.canonical_label != label:
            term.canonical_label = label
            term.label_norm = _norm(label)
        return term
    label = label or mondo_id
    term = OntologyTerm(dimension=_DIMENSION, canonical_label=label,
                        label_norm=_norm(label), definition=definition)
    db.add(term)
    db.flush()
    counts.terms += 1
    _add_xref(db, counts, term, "MONDO", mondo_id)   # the identity xref edges resolve parents by
    return term


def ingest(path: Path, db) -> _Counts:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    graphs = data.get("graphs") or []
    counts = _Counts()
    by_id: dict[str, OntologyTerm] = {}
    obsolete = 0
    for graph in graphs:
        # ── PASS 1: terms + synonyms + xrefs (so no edge dangles in pass 2) ──
        for i, node in enumerate(graph.get("nodes", []) or []):
            mid = _mondo_id(node.get("id", ""))
            if not mid or node.get("type") not in (None, "CLASS"):
                continue
            meta = node.get("meta") or {}
            label = node.get("lbl")
            definition = (meta.get("definition") or {}).get("val")
            term = _get_or_create_by_mondo(db, counts, mid, label, definition)
            by_id[mid] = term
            if meta.get("deprecated"):
                if getattr(term, "status", None) != "obsolete":
                    term.status = "obsolete"
                    obsolete += 1
            for syn in meta.get("synonyms", []) or []:
                val = (syn or {}).get("val")
                if val:
                    _add_synonym(db, counts, term, val)
            for x in meta.get("xrefs", []) or []:
                val = (x or {}).get("val", "")
                if ":" in val:
                    prefix, ext = val.split(":", 1)
                    vocab = _VOCAB_MAP.get(prefix.upper())
                    if vocab and ext:
                        _add_xref(db, counts, term, vocab, ext)
            if i % 500 == 0:
                db.flush()
        db.flush()
        # ── PASS 2: is_a edges (child=sub, parent=obj) ──
        for edge in graph.get("edges", []) or []:
            if edge.get("pred") not in _ISA_PREDS:
                continue
            child = by_id.get(_mondo_id(edge.get("sub", "")) or "")
            parent = by_id.get(_mondo_id(edge.get("obj", "")) or "")
            if child is not None and parent is not None and child.id != parent.id:
                _add_relation(db, counts, parent, child)
    db.commit()
    print(f"ingest_mondo: terms+{counts.terms} synonyms+{counts.synonyms} "
          f"relations+{counts.relations} xrefs+{counts.xrefs} obsoleted={obsolete} "
          f"(from {Path(path).name}, {len(by_id)} MONDO classes)")
    return counts


def main(argv: list[str]) -> int:
    path = Path(argv[1]) if len(argv) > 1 else _FIXTURE
    if not path.exists():
        print(f"ingest_mondo: ERROR file not found: {path}")
        return 1
    db = SessionLocal()
    try:
        ingest(path, db)
    finally:
        db.close()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))

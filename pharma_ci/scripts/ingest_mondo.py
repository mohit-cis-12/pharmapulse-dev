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
from app.models.ontology import OntologyRelation, OntologyTerm, OntologyXref  # noqa: E402
from app.ontology import _norm  # noqa: E402
from scripts.seed_ontology import _Counts, _add_synonym, _add_xref  # noqa: E402

try:  # streaming parser — present in the image (requirements.txt); optional for the fixture path.
    import ijson  # type: ignore
except ImportError:  # pragma: no cover - fixture/dev without the dep
    ijson = None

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


def _unique_label(db, label: str, mondo_id: str, *, exclude_id=None) -> tuple[str, str]:
    """``(label, label_norm)`` guaranteed not to collide with a DIFFERENT term's normalized label.
    The full MONDO release has distinct classes that normalize to the same label (notably many
    'obsolete X' terms), which would violate uq_ontology_term_dim_norm; when a clash is found we
    disambiguate with the MONDO id so both classes survive as their own (id-keyed) term."""
    norm = _norm(label)
    q = select(OntologyTerm.id).where(
        OntologyTerm.dimension == _DIMENSION, OntologyTerm.label_norm == norm)
    if exclude_id is not None:
        q = q.where(OntologyTerm.id != exclude_id)
    if db.execute(q).first() is None:
        return label, norm
    label = f"{label} [{mondo_id}]"
    return label, _norm(label)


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
            term.canonical_label, term.label_norm = _unique_label(
                db, label, mondo_id, exclude_id=term.id)
            db.flush()   # autoflush is off — flush so a sibling rename/create in the same batch
            #              sees this term's NEW label_norm (mirrors the create path's flush below)
        return term
    label, norm = _unique_label(db, label or mondo_id, mondo_id)
    term = OntologyTerm(dimension=_DIMENSION, canonical_label=label,
                        label_norm=norm, definition=definition)
    db.add(term)
    db.flush()
    counts.terms += 1
    _add_xref(db, counts, term, "MONDO", mondo_id)   # the identity xref edges resolve parents by
    return term


def _add_relation_by_id(db, counts: _Counts, parent_id, child_id, relation: str = "is_a") -> None:
    """is_a edge by term id (the streaming pass holds only ids, not ORM objects). Idempotent."""
    if parent_id == child_id:
        return
    exists = db.execute(
        select(OntologyRelation.id).where(
            OntologyRelation.parent_id == parent_id,
            OntologyRelation.child_id == child_id,
            OntologyRelation.relation == relation,
        )
    ).first()
    if exists is not None:
        return
    db.add(OntologyRelation(parent_id=parent_id, child_id=child_id, relation=relation))
    counts.relations += 1


def _process_node(db, counts: _Counts, node: dict, by_id: dict[str, object],
                  seen_xref: set) -> int:
    """PASS-1 body for one OBO node: upsert the term + synonyms + xrefs; record its id in ``by_id``.
    Returns 1 if it was newly obsoleted, else 0. Shared by the streaming and in-memory paths.

    The DB-exists dedup in the _add_* helpers can't see siblings added in the SAME (un-flushed) batch,
    and the real release routinely repeats a normalized synonym within one term and a code (vocab,
    external_id — a global key) across terms in one batch. In-memory seen-sets close that window:
    ``seen_syn`` per node (the synonym key is (term, synonym_norm)); ``seen_xref`` across the run."""
    mid = _mondo_id(node.get("id", ""))
    if not mid or node.get("type") not in (None, "CLASS"):
        return 0
    meta = node.get("meta") or {}
    term = _get_or_create_by_mondo(db, counts, mid, node.get("lbl"),
                                   (meta.get("definition") or {}).get("val"))
    by_id[mid] = term.id
    # Two-directional: a release can also RE-ASSERT a previously-obsoleted class as active (B8 round-trip),
    # so set status from the current release's deprecated flag rather than only ever flipping to obsolete.
    obsoleted = 0
    new_status = "obsolete" if meta.get("deprecated") else "active"
    if getattr(term, "status", None) != new_status:
        term.status = new_status
        if new_status == "obsolete":
            obsoleted = 1
    seen_syn: set[str] = set()
    for syn in meta.get("synonyms", []) or []:
        val = (syn or {}).get("val")
        if not val:
            continue
        sn = _norm(val)
        if sn in seen_syn:
            continue
        seen_syn.add(sn)
        _add_synonym(db, counts, term, val)
    for x in meta.get("xrefs", []) or []:
        val = (x or {}).get("val", "")
        if ":" not in val:
            continue
        prefix, ext = val.split(":", 1)
        vocab = _VOCAB_MAP.get(prefix.upper())
        if not (vocab and ext):
            continue
        key = (vocab, ext)
        if key in seen_xref:
            counts.xrefs_skipped += 1   # this code was already claimed (by another term) this run
            continue
        seen_xref.add(key)
        _add_xref(db, counts, term, vocab, ext)
    return obsoleted


def _process_edge(db, counts: _Counts, edge: dict, by_id: dict[str, object], seen_rel: set) -> None:
    """PASS-2 body for one OBO edge: add the is_a relation (child=sub, parent=obj) by id. ``seen_rel``
    dedups a (parent, child) pair repeated within an un-committed batch (the same constraint window)."""
    if edge.get("pred") not in _ISA_PREDS:
        return
    child_id = by_id.get(_mondo_id(edge.get("sub", "")) or "")
    parent_id = by_id.get(_mondo_id(edge.get("obj", "")) or "")
    if child_id is None or parent_id is None or child_id == parent_id:
        return
    key = (str(parent_id), str(child_id))
    if key in seen_rel:
        return
    seen_rel.add(key)
    _add_relation_by_id(db, counts, parent_id, child_id)


def ingest(path: Path, db, *, stream: bool | None = None) -> _Counts:
    """Two-pass MONDO ingest. ``stream`` (default: auto = use ijson when available) streams the
    OBO-Graph-JSON node/edge arrays off disk so peak memory stays flat over the ~105MB full release
    (PASS 1 commits+expunges in batches and keeps only id mappings; PASS 2 re-reads the file for
    edges). The in-memory path (json.loads) is the fallback for the small fixture / no-ijson dev."""
    counts = _Counts()
    by_id: dict[str, object] = {}   # MONDO id -> term.id (ids only → flat memory across 30k terms)
    seen_xref: set = set()          # (vocab, external_id) added this run — closes the in-batch dedup gap
    seen_rel: set = set()           # (parent_id, child_id) added this run
    obsolete = 0
    use_stream = (ijson is not None) if stream is None else stream
    if use_stream and ijson is not None:
        # PASS 1: stream nodes; commit + expunge every batch so the session never holds the whole graph.
        n = 0
        with open(path, "rb") as f:
            for node in ijson.items(f, "graphs.item.nodes.item"):
                obsolete += _process_node(db, counts, node, by_id, seen_xref)
                n += 1
                if n % 2000 == 0:
                    db.commit()
                    db.expunge_all()   # ids in by_id survive; ORM objects released
        db.commit()
        db.expunge_all()
        # PASS 2: re-read the file for edges (terms now all persisted; resolve parents by id).
        with open(path, "rb") as f:
            m = 0
            for edge in ijson.items(f, "graphs.item.edges.item"):
                _process_edge(db, counts, edge, by_id, seen_rel)
                m += 1
                if m % 5000 == 0:
                    db.commit()
        db.commit()
    else:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        for graph in data.get("graphs") or []:
            for i, node in enumerate(graph.get("nodes", []) or []):
                obsolete += _process_node(db, counts, node, by_id, seen_xref)
                if i % 500 == 0:
                    db.flush()
            db.flush()
            for edge in graph.get("edges", []) or []:
                _process_edge(db, counts, edge, by_id, seen_rel)
        db.commit()
    print(f"ingest_mondo: terms+{counts.terms} synonyms+{counts.synonyms} "
          f"relations+{counts.relations} xrefs+{counts.xrefs} xrefs_skipped={counts.xrefs_skipped} "
          f"obsoleted={obsolete} (from {Path(path).name}, {len(by_id)} MONDO classes, "
          f"{'streaming' if use_stream and ijson is not None else 'in-memory'})")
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

"""Ontology service (D10 — P070 S001/S003 MVP, slice 2.3).

The read API over the ontology store (:mod:`app.models.ontology`):

* ``normalize``        — resolve a free-text label to its canonical term within a
  dimension (case-insensitive exact match on the canonical label, else on a
  synonym). The validation/canonicalization primitive enrichment + screening call.
* ``ancestors`` / ``descendants`` — DAG roll-up traversal (BFS up / down,
  deduped, multi-parent safe) for "all of cardiometabolic"-style queries.
* ``indication_keys_for`` — the enrichment bridge: normalize a list of content
  labels in the 'indication' dimension and return the uppercased canonical keys
  (e.g. NASH/NAFLD-derived labels → MASH/MASLD).

Flat module (repo convention). Reads only — never commits; the caller owns the
transaction. All helpers are defensive: an empty/absent ontology returns empty
results rather than raising.
"""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.ontology import OntologyRelation, OntologySynonym, OntologyTerm, OntologyXref


def _norm(text: str | None) -> str:
    """Lowercase + trim — the identity key used for label/synonym matching."""
    return (text or "").strip().lower()


def normalize(db: Session, text: str, dimension: str):
    """Resolve ``text`` to its canonical :class:`OntologyTerm` in ``dimension``.

    Case-insensitive exact match on ``label_norm`` first, then on a synonym's
    ``synonym_norm``. Returns ``None`` when nothing matches.
    """
    key = _norm(text)
    if not key:
        return None

    term = db.execute(
        select(OntologyTerm).where(
            OntologyTerm.dimension == dimension,
            OntologyTerm.label_norm == key,
        )
    ).scalars().first()
    if term is not None:
        return term

    # Fall back to a synonym, constrained to the same dimension via the term join.
    return db.execute(
        select(OntologyTerm)
        .join(OntologySynonym, OntologySynonym.term_id == OntologyTerm.id)
        .where(
            OntologyTerm.dimension == dimension,
            OntologySynonym.synonym_norm == key,
        )
    ).scalars().first()


def ancestors(db: Session, term_id) -> list[OntologyTerm]:
    """All ancestor terms of ``term_id`` (BFS up the DAG, deduped)."""
    seen: set = set()
    out: list[OntologyTerm] = []
    frontier = [term_id]
    while frontier:
        parent_ids = [
            pid
            for (pid,) in db.execute(
                select(OntologyRelation.parent_id).where(
                    OntologyRelation.child_id.in_(frontier)
                )
            )
        ]
        nxt = [pid for pid in dict.fromkeys(parent_ids) if pid not in seen]
        if not nxt:
            break
        seen.update(nxt)
        terms = db.execute(
            select(OntologyTerm).where(OntologyTerm.id.in_(nxt))
        ).scalars().all()
        out.extend(terms)
        frontier = nxt
    return out


def descendants(db: Session, term_id) -> list[OntologyTerm]:
    """All descendant terms of ``term_id`` (BFS down the DAG, deduped)."""
    seen: set = set()
    out: list[OntologyTerm] = []
    frontier = [term_id]
    while frontier:
        child_ids = [
            cid
            for (cid,) in db.execute(
                select(OntologyRelation.child_id).where(
                    OntologyRelation.parent_id.in_(frontier)
                )
            )
        ]
        nxt = [cid for cid in dict.fromkeys(child_ids) if cid not in seen]
        if not nxt:
            break
        seen.update(nxt)
        terms = db.execute(
            select(OntologyTerm).where(OntologyTerm.id.in_(nxt))
        ).scalars().all()
        out.extend(terms)
        frontier = nxt
    return out


def keys_under(db: Session, term_id) -> set[str]:
    """P1-B6 — the registry indication keys whose ontology term is ``term_id`` OR one of its
    descendants (the rollup set). Powers 'my therapeutic area' (a parent term → all its child
    indications) for the brief/digest rollups (P4-C4/C8) and the class taxonomy (P3-A6)."""
    from app.models.therapy_area import TherapyArea

    term_ids = {term_id} | {t.id for t in descendants(db, term_id)}
    rows = db.execute(
        select(TherapyArea.key).where(TherapyArea.ontology_term_id.in_(term_ids))
    ).all()
    return {k for (k,) in rows}


def keys_for_rollup(db: Session, indication_key: str) -> set[str]:
    """P1-B6 — the rollup expansion for one indication: itself PLUS every registry indication under
    its ontology term (its disease-subtree). Falls back to ``{indication_key}`` when the indication
    has no ontology link (no rollup possible)."""
    from app.models.therapy_area import TherapyArea

    term_id = db.execute(
        select(TherapyArea.ontology_term_id).where(TherapyArea.key == indication_key)
    ).scalar_one_or_none()
    if term_id is None:
        return {indication_key}
    return keys_under(db, term_id) | {indication_key}


def registry_key_for_term(db: Session, term_id) -> str | None:
    """The tracked registry indication whose ontology term is ``term_id`` OR its NEAREST ancestor — so
    a resolved disease SUBTYPE (e.g. 'alcoholic hepatitis', a child of ALD's term in the MONDO DAG)
    maps to the indication that COVERS it (ALD). None when no tracked indication is at or above the
    term. The content-tagging inverse of ``keys_under`` (which rolls DOWN); needed because the full
    MONDO ingest turns former curated synonyms into their own subtype terms."""
    from app.models.therapy_area import TherapyArea

    if term_id is None:
        return None
    bound = dict(db.execute(
        select(TherapyArea.ontology_term_id, TherapyArea.key)
        .where(TherapyArea.ontology_term_id.isnot(None), TherapyArea.enabled.is_(True))
    ).all())
    if not bound:
        return None
    if term_id in bound:
        return bound[term_id]
    for anc in ancestors(db, term_id):   # BFS up → the nearest tracked ancestor wins
        if anc.id in bound:
            return bound[anc.id]
    return None


def indication_keys_for(db: Session, labels: list[str]) -> list[str]:
    """Normalize ``labels`` in the 'indication' dimension → uppercased tracked-indication keys.

    The enrichment bridge: each content label is resolved through the ontology (label or synonym),
    then ROLLED UP to the nearest tracked registry indication via ``registry_key_for_term`` — so a
    disease subtype the full MONDO ingest split into its own term (e.g. 'alcoholic hepatitis', under
    ALD) still tags its covering indication (ALD). A seeded term that already IS the registry key
    falls back to its canonical label. Unresolved / untracked labels are dropped; order-preserving,
    deduped. (Before the MONDO ingest this just uppercased the canonical label — which silently
    dropped any synonym that became a distinct MONDO term.)
    """
    keys: list[str] = []
    for label in labels or []:
        term = normalize(db, label, "indication")
        if term is None:
            continue
        key = registry_key_for_term(db, term.id)
        if key is None and term.canonical_label:
            key = term.canonical_label   # a seeded term whose canonical label IS the registry key
        if key:
            keys.append(key.upper())
    return list(dict.fromkeys(keys))


def xrefs_for(db: Session, term_id, vocab: str | None = None) -> list[str]:
    """The external cross-reference codes for a term (P1-B4). ``vocab`` filters to one vocabulary
    (e.g. ``"MeSH"`` → ``["D065626"]``); ``None`` returns all. The interop bridge — lets consumers
    map an ontology term to its MeSH (CT.gov/PubMed), ICD-11 (clinical coding) or DOID/UMLS codes
    without a hand-curated alias literal. Populated by the MONDO ingest (B3). Sorted, deduped."""
    if term_id is None:
        return []
    stmt = select(OntologyXref.external_id).where(OntologyXref.term_id == term_id)
    if vocab:
        stmt = stmt.where(OntologyXref.vocab == vocab)
    return sorted({x for x in db.execute(stmt.distinct()).scalars().all() if x})

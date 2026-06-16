"""P3-A6 / P1-B seeding — link registry indications to their MONDO terms + bind a config class.

After the full MONDO release is ingested (scripts/ingest_mondo.py), this connects the live registry to
the real disease DAG:

  1. For each enabled indication it resolves the matching MONDO-xref'd ontology term (by the indication's
     own label + synonyms, normalized) and points ``therapy_areas.ontology_term_id`` at it.
  2. It binds the shared ``ci-default`` config-template class to the MONDO disease ROOT, so
     ``config_template_class_for`` walks any indication's ontology position up to ci-default — i.e. every
     indication infers the default class from the ontology instead of a hardcode. This is
     behaviour-preserving (every feed already uses ci-default); finer-grained disease-class templates
     (e.g. a distinct 'liver disease' class) are a later product decision, layered on the same mechanism.

Idempotent + reversible: ``dry_run`` (default) reports the resolved (indication → MONDO term) matches and
the class binding WITHOUT writing. ``--apply`` performs them. Re-running is a no-op once bound.

    python scripts/bind_indications_to_mondo.py            # dry-run: show what it would bind
    python scripts/bind_indications_to_mondo.py --apply    # link the indications + bind the class
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import select  # noqa: E402

from app.database import SessionLocal  # noqa: E402
from app.models.config_template import ConfigTemplate  # noqa: E402
from app.models.ontology import OntologySynonym, OntologyTerm, OntologyXref  # noqa: E402
from app.models.therapy_area import TherapyArea  # noqa: E402
from app.ontology import _norm  # noqa: E402

_DIMENSION = "indication"
_DISEASE_ROOT = "MONDO:0000001"   # 'disease or disorder' — the MONDO root every disease is_a*
_CLASS_KEY = "ci-default"

# Verified canonical MONDO terms for the current registry indications — confirmed against the ingested
# release by label + synonyms + ancestry. Always the BROAD disease term, never a subtype: ALD →
# alcoholic liver disease (MONDO:0043693), NOT alcoholic hepatitis (MONDO:0001505, which is_a it); AUD →
# MONDO:0002046, whose MONDO label is 'alcohol abuse' but which is a LEAF that folds alcoholism /
# alcohol dependence / addiction in AS SYNONYMS (ICD-10 F10.1x) — i.e. the broadest available
# alcohol-use-disorder cluster node (MONDO has no separate broader 'alcohol use disorder' parent).
# Pinning beats fuzzy name-matching, which mis-hit both ALD and AUD. New (non-pinned) indications fall
# through to the by-name resolver as report-only 'proposed', and onboarding confirms the match.
_INDICATION_MONDO = {
    "MASH": "MONDO:0007027",   # metabolic dysfunction-associated steatohepatitis (MASH / NASH)
    "AUD":  "MONDO:0002046",   # MONDO label 'alcohol abuse'; broadest AUD-cluster leaf (dependence = synonym)
    "ALD":  "MONDO:0043693",   # alcoholic liver disease (broad), not the alcoholic hepatitis subtype
    "PBC":  "MONDO:0005388",   # primary biliary cholangitis (broad; the numbered MONDO terms are subtypes)
}


def _term_by_mondo(db, mondo_id: str):
    return db.execute(
        select(OntologyTerm).join(OntologyXref, OntologyXref.term_id == OntologyTerm.id)
        .where(OntologyXref.vocab == "MONDO", OntologyXref.external_id == mondo_id,
               OntologyTerm.dimension == _DIMENSION)
    ).scalars().first()


def _candidate_norms(db, ta: TherapyArea) -> list[str]:
    """Normalized strings to match an indication onto a MONDO term: its current ontology term's
    canonical label + synonyms, plus the registry label. The bare registry KEY (an internal short
    token like AUD/ALD) is deliberately NOT a candidate — it collides with unrelated abbreviations
    across a 30k-term release and would silently mis-bind."""
    norms: list[str] = [_norm(ta.label or "")]
    if ta.ontology_term_id is not None:
        seed = db.get(OntologyTerm, ta.ontology_term_id)
        if seed is not None:
            norms.append(seed.label_norm)
            for (sn,) in db.execute(select(OntologySynonym.synonym_norm)
                                    .where(OntologySynonym.term_id == seed.id)).all():
                norms.append(sn)
    return [n for n in dict.fromkeys(norms) if n]


def _resolve_mondo_term(db, ta: TherapyArea):
    """Find the MONDO-xref'd term that matches one of the indication's names. Prefers a canonical-label
    match over a synonym match; returns (term, how) or (None, reason)."""
    norms = _candidate_norms(db, ta)
    if not norms:
        return None, "no candidate names"
    # canonical-label match first (most reliable). Ambiguity guard: >1 distinct MONDO term for a name
    # is treated as UNRESOLVED, not arbitrary first-hit — better to ask (onboarding) than mis-bind.
    for n in norms:
        rows = db.execute(
            select(OntologyTerm).join(OntologyXref, OntologyXref.term_id == OntologyTerm.id)
            .where(OntologyTerm.dimension == _DIMENSION, OntologyTerm.label_norm == n,
                   OntologyXref.vocab == "MONDO")
        ).scalars().all()
        if len(rows) > 1:
            return None, f"ambiguous: {len(rows)} MONDO terms share label {n!r}"
        if rows:
            return rows[0], f"label≈{n!r}"
    # else a synonym match (same ambiguity guard)
    for n in norms:
        rows = db.execute(
            select(OntologyTerm)
            .join(OntologySynonym, OntologySynonym.term_id == OntologyTerm.id)
            .join(OntologyXref, OntologyXref.term_id == OntologyTerm.id)
            .where(OntologyTerm.dimension == _DIMENSION, OntologySynonym.synonym_norm == n,
                   OntologyXref.vocab == "MONDO")
        ).scalars().unique().all()
        if len(rows) > 1:
            return None, f"ambiguous: {len(rows)} MONDO terms share synonym {n!r}"
        if rows:
            return rows[0], f"synonym≈{n!r}"
    return None, "no MONDO term matched its names"


def _is_active(ta: TherapyArea) -> bool:
    return (getattr(ta, "status", "active") or "active") == "active"


def bind(db, *, dry_run: bool = True, apply_fuzzy: bool = False) -> dict:
    """Link indications + bind the class. PINNED indications auto-apply; FUZZY (by-name) resolutions
    are report-only ('proposed') unless ``apply_fuzzy`` — they need human confirmation. A claimed-set
    guard mirrors link_registry_to_mondo: a term already held by another ACTIVE indication is reported
    'skipped_taken' rather than written (the partial-unique index uq_therapy_area_active_ontology_term
    is on active rows, so a double-claim would otherwise abort the whole run), and a pre-existing link
    is never silently clobbered. Per-row flush localizes any residual collision to one key."""
    results: list[dict] = []
    all_tas = db.execute(select(TherapyArea)).scalars().all()
    # which ontology term each ACTIVE indication already owns (the constraint's scope)
    claimed: dict = {t.ontology_term_id: t.key for t in all_tas
                     if t.ontology_term_id and _is_active(t)}
    tas = [t for t in sorted(all_tas, key=lambda t: (t.position or 0, t.key)) if t.enabled]
    for ta in tas:
        pinned = _INDICATION_MONDO.get(ta.key.upper())
        if pinned:
            term, how, is_fuzzy = _term_by_mondo(db, pinned), f"pinned {pinned}", False
            if term is None:
                results.append({"key": ta.key, "action": "unresolved",
                                "why": f"pinned {pinned} absent — ingest the MONDO release first"})
                continue
        else:
            term, how = _resolve_mondo_term(db, ta)
            is_fuzzy = True
            if term is None:
                results.append({"key": ta.key, "action": "unresolved", "why": how})
                continue
        already = ta.ontology_term_id == term.id
        holder = claimed.get(term.id)
        if already:
            results.append({"key": ta.key, "action": "already-linked",
                            "mondo_term": term.canonical_label, "match": how})
            continue
        if holder is not None and holder != ta.key:
            results.append({"key": ta.key, "action": "skipped_taken", "mondo_term": term.canonical_label,
                            "match": how, "why": f"term already owned by active indication {holder!r}"})
            continue
        write = (not dry_run) and _is_active(ta) and (apply_fuzzy or not is_fuzzy)
        results.append({"key": ta.key, "match": how, "mondo_term": term.canonical_label,
                        "action": ("link" if write else ("proposed" if is_fuzzy else "would-link"))})
        if write:
            old = ta.ontology_term_id
            if old in claimed and claimed[old] == ta.key:
                del claimed[old]
            ta.ontology_term_id = term.id
            claimed[term.id] = ta.key
            db.flush()   # surface any residual collision as a per-row error, not a whole-run abort

    # bind ci-default to the disease root (so config_template_class_for resolves for everything)
    root = _term_by_mondo(db, _DISEASE_ROOT)
    class_status: dict = {"class": _CLASS_KEY, "root": _DISEASE_ROOT,
                          "root_present": root is not None}
    if root is not None:
        tmpl = db.execute(select(ConfigTemplate).where(
            ConfigTemplate.class_key == _CLASS_KEY)).scalars().first()
        if tmpl is None:
            class_status["action"] = "no ci-default template found (run the config-template migration first)"
        elif tmpl.ontology_term_id == root.id:
            class_status["action"] = "already-bound"
        else:
            class_status["action"] = "bind" if not dry_run else "would-bind"
            if not dry_run:
                tmpl.ontology_term_id = root.id

    if not dry_run:
        db.commit()

    def n(*actions):
        return sum(1 for r in results if r["action"] in actions)
    return {"dry_run": dry_run, "apply_fuzzy": apply_fuzzy, "indications": len(tas),
            "linked": n("link", "already-linked"), "proposed": n("proposed"),
            "skipped_taken": n("skipped_taken"), "unresolved": n("unresolved"),
            "results": results, "class_binding": class_status}


def main(argv: list[str]) -> int:
    apply = "--apply" in argv
    apply_fuzzy = "--apply-fuzzy" in argv   # also auto-write by-name (non-pinned) resolutions
    import json
    with SessionLocal() as db:
        summary = bind(db, dry_run=not (apply or apply_fuzzy), apply_fuzzy=apply_fuzzy)
    print(json.dumps(summary, indent=2, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))

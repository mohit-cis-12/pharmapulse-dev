"""Config-template class taxonomy (P3-A6) — map an indication's ontology term to its config class.

A feed's disease has a position in the MONDO ontology DAG; a config-template CLASS is bound to a
disease-class term (``config_templates.ontology_term_id``). ``config_template_class_for`` finds the
NEAREST self-or-ancestor term that a template is bound to — so onboarding #3,001 inherits the right
class from its ontology position automatically (e.g. a new NASH variant under 'liver disease' picks up
the 'liver disease' template), no manual class assignment.

Mechanism only here; the class↔term bindings are seeded once the MONDO data is ingested (deliberate
op). With no bindings it returns None (the feed simply has no inferred class — onboarding asks).
"""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.config_template import ConfigTemplate


def config_template_class_for(db: Session, ontology_term_id) -> str | None:
    """The class_key of the nearest config-template bound to ``ontology_term_id`` or one of its
    ancestors (nearest wins); None if no ancestor (incl. the term itself) is bound."""
    if ontology_term_id is None:
        return None
    bound = dict(db.execute(
        select(ConfigTemplate.ontology_term_id, ConfigTemplate.class_key)
        .where(ConfigTemplate.ontology_term_id.isnot(None))
    ).all())
    if not bound:
        return None
    if ontology_term_id in bound:  # the term itself is a class
        return bound[ontology_term_id]
    from app import ontology
    for anc in ontology.ancestors(db, ontology_term_id):  # BFS up = nearest ancestors first
        if anc.id in bound:
            return bound[anc.id]
    return None


def class_for_indication(db: Session, indication_key: str) -> str | None:
    """Convenience: the inferred config class for a registry indication (via its ontology link)."""
    from app.models.therapy_area import TherapyArea

    term_id = db.execute(
        select(TherapyArea.ontology_term_id).where(TherapyArea.key == indication_key)
    ).scalar_one_or_none()
    return config_template_class_for(db, term_id) if term_id is not None else None

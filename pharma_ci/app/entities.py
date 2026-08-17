"""Entity persistence + normalization (Plan.txt §6).

The LLM enrichment already extracts entities — companies, products,
molecules, indications, geographies, trial IDs. This module:

* persists them as queryable ``article_entities`` rows (one per entity), and
* normalizes aliases through the ``entity_aliases`` table so "Lilly",
  "Eli Lilly and Company" and "LLY" collapse to one canonical name.

Without normalization the CI is incoherent — the same company lives under
several names and counts/joins fragment.
"""
from __future__ import annotations

import logging

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.models.article import ArticleEntity, EntitySource, EntityType
from app.models.user import AliasEntityType, EntityAlias

logger = logging.getLogger(__name__)

# Which enrichment list maps to which (EntityType, alias-table type | None).
# alias type is None for entity kinds the alias table doesn't cover — those
# pass through normalization unchanged.
_ENRICHMENT_FIELDS: list[tuple[str, EntityType, AliasEntityType | None]] = [
    ("companies", EntityType.company, AliasEntityType.company),
    ("products", EntityType.product, AliasEntityType.product),
    ("molecules", EntityType.molecule, AliasEntityType.molecule),
    ("therapy_areas", EntityType.therapy_area, None),
    ("indications", EntityType.indication, None),
    ("geography", EntityType.geography, None),
    ("trial_ids", EntityType.trial_id, None),
]


def load_alias_map(db: Session) -> dict[tuple[str, str], str]:
    """Return ``{(alias_lower, alias_entity_type_value): canonical_name}``."""
    rows = db.execute(select(EntityAlias)).scalars().all()
    out: dict[tuple[str, str], str] = {}
    for r in rows:
        if r.alias and r.entity_type and r.canonical_name:
            out[(r.alias.strip().lower(), r.entity_type.value)] = r.canonical_name
    return out


def _coerce_name(value: object) -> str:
    """Pull a clean string name out of a str or ``{'name': ...}`` dict.

    The LLM sometimes returns companies as ``["Novo Nordisk"]`` and sometimes
    as ``[{"name": "Novo Nordisk", "role": "sponsor"}]`` — handle both.
    """
    if isinstance(value, dict):
        value = value.get("name") or value.get("value") or ""
    return str(value or "").strip()


def normalize(
    value: str,
    alias_type: AliasEntityType | None,
    alias_map: dict[tuple[str, str], str],
) -> str:
    """Map ``value`` to its canonical form via the alias table.

    Falls back to the input value when there is no alias entry.

    Resolution FOLLOWS THE CHAIN. A single hop leaves the table's own transitive entries
    inconsistent, which defeats the point of aliasing: measured on staging, 12 aliases point at a
    name that is itself aliased, so

        "NVS"      -> "Novartis"                     (one hop, stops here)
        "Novartis" -> "Novartis Pharmaceuticals"     (one hop, stops here)

    left the same company under TWO canonical names, and articles about it never grouped. Same for
    ``"IAB 57" -> "IAB57" -> "177Lu-DOTAGA-IAB57"``.

    CYCLES are real in the data, not hypothetical: ``lb2102 -> DJI136`` and ``dji136 -> LB2102``
    are mutual, so a naive loop would never terminate. The visited-set makes a cycle stop at the
    last name reached and, because iteration order is fixed by the starting value, the result is
    deterministic — the same input always yields the same canonical, which is what entity grouping
    actually requires. The underlying data problem is a curation fix; `lint_entity_aliases.py`
    reports it. The hop cap is a belt-and-braces bound.
    """
    if alias_type is not None:
        seen = {value.lower()}
        current = value
        for _hop in range(8):
            canonical = alias_map.get((current.lower(), alias_type.value))
            if not canonical or canonical.lower() in seen:
                break
            seen.add(canonical.lower())
            current = canonical
        if current != value:
            return current
    # INN molecule names are lowercase by WHO convention — case-canonicalize
    # so "Semaglutide" and "semaglutide" don't fragment into two entities.
    if alias_type == AliasEntityType.molecule:
        return value.lower()
    return value


def persist_article_entities(
    db: Session,
    article_id: object,
    enrichment: dict,
    *,
    confidence: float | None = None,
) -> int:
    """Replace an article's ``article_entities`` rows from its enrichment.

    Delete-then-insert keeps it idempotent if an article is re-enriched.
    Returns the number of entity rows written.
    """
    alias_map = load_alias_map(db)
    db.execute(
        delete(ArticleEntity).where(ArticleEntity.article_id == article_id)
    )

    seen: set[tuple[str, str]] = set()
    rows: list[ArticleEntity] = []

    def _add(raw: object, etype: EntityType, alias_type: AliasEntityType | None) -> None:
        name = _coerce_name(raw)
        if not name or len(name) > 500:
            return
        norm = normalize(name, alias_type, alias_map)
        key = (etype.value, norm.lower())
        if key in seen:
            return
        seen.add(key)
        rows.append(
            ArticleEntity(
                article_id=article_id,
                entity_type=etype,
                entity_value=name,
                normalized_value=norm,
                confidence=confidence,
                source=EntitySource.llm,
            )
        )

    for field, etype, alias_type in _ENRICHMENT_FIELDS:
        values = enrichment.get(field)
        if isinstance(values, list):
            for v in values:
                _add(v, etype, alias_type)

    regulator = enrichment.get("regulatory_body")
    if regulator:
        _add(regulator, EntityType.regulator, None)

    if rows:
        db.add_all(rows)
    return len(rows)

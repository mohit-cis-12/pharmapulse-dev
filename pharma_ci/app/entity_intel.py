"""Final-Alert Debrief: extract durable background intel from shipped alerts.

Flow:
  1. ``extract_intel(db, text)``  — LLM reads a finished alert and proposes
     per-entity factual items (company / asset), names canonicalized via the
     alias table. Nothing is written — the proposal is reviewed by the user.
  2. ``save_items(db, items, ...)`` — persist the approved items as
     :class:`EntityIntel` rows.
  3. ``intel_context(db, names)`` — format the accumulated intel for a set of
     canonical entity names, to feed back into future generation (battlecards,
     skills/summaries) so the knowledge base learns from every alert.
"""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.entities import load_alias_map, normalize
from app.llm import classify_json
from app.models.entity_intel import EntityIntel
from app.models.user import AliasEntityType

# entity_type string -> alias bucket used for canonicalization
_ALIAS_FOR: dict[str, AliasEntityType] = {
    "company": AliasEntityType.company,
    "product": AliasEntityType.product,
    "molecule": AliasEntityType.molecule,
}

_VALID_CATEGORIES = {
    "pipeline",
    "clinical",
    "regulatory",
    "deal",
    "commercial",
    "other",
}

_EXTRACT_SYSTEM = (
    "You are a pharmaceutical competitive-intelligence analyst. You read a "
    "finished, client-shared CI alert and distill DURABLE background facts "
    "about each company and drug asset it mentions. A durable fact is one that "
    "stays useful for future analysis (pipeline status, trial readouts, "
    "regulatory milestones, deals/partnerships, commercial footprint, "
    "mechanism, leadership). Ignore transient phrasing, opinions, and generic "
    "market commentary. Be precise and concise. Reply with a single JSON object."
)


def _extract_prompt(text: str) -> str:
    return (
        "From the ALERT below, extract durable background-intel facts about each "
        "COMPANY and ASSET (drug / molecule / product) mentioned.\n\n"
        "Return JSON shaped exactly as:\n"
        '{"entities":[{"name":"<entity name>","type":"company|product|molecule",'
        '"facts":[{"fact":"<one concise factual sentence>",'
        '"category":"pipeline|clinical|regulatory|deal|commercial|other"}]}]}\n\n'
        "Rules: one clear fact per item; no duplicates; skip entities you have "
        "no concrete fact for; prefer specifics (phase, dates, endpoints, "
        "$ figures) when present.\n\n"
        f"ALERT:\n{text[:12000]}"
    )


def extract_intel(db: Session, text: str) -> list[dict]:
    """LLM-extract per-entity intel from a finished alert.

    Returns ``[{entity_type, entity_value (canonical), name (as written),
    facts: [{fact, category}]}]``. Empty list on failure or no signal.
    """
    text = (text or "").strip()
    if len(text) < 20:
        return []
    data = classify_json(_EXTRACT_SYSTEM, _extract_prompt(text))
    ents = data.get("entities") if isinstance(data, dict) else None
    if not isinstance(ents, list):
        return []

    alias_map = load_alias_map(db)
    out: list[dict] = []
    seen: set[tuple[str, str, str]] = set()
    for e in ents:
        if not isinstance(e, dict):
            continue
        name = str(e.get("name") or "").strip()
        etype = str(e.get("type") or "company").strip().lower()
        if etype not in _ALIAS_FOR:
            etype = "company"
        if not name:
            continue
        canonical = normalize(name, _ALIAS_FOR[etype], alias_map)

        facts: list[dict] = []
        for f in e.get("facts") or []:
            if isinstance(f, dict):
                ftext = str(f.get("fact") or "").strip()
                cat = str(f.get("category") or "other").strip().lower()
            else:
                ftext = str(f or "").strip()
                cat = "other"
            if not ftext:
                continue
            if cat not in _VALID_CATEGORIES:
                cat = "other"
            key = (etype, canonical.lower(), ftext.lower())
            if key in seen:
                continue
            seen.add(key)
            facts.append({"fact": ftext[:1000], "category": cat})

        if facts:
            out.append(
                {
                    "entity_type": etype,
                    "entity_value": canonical,
                    "name": name,
                    "facts": facts,
                }
            )
    return out


def save_items(
    db: Session,
    items: list[dict],
    *,
    source_label: str | None,
    created_by=None,
) -> int:
    """Persist approved intel items. Returns the number of facts written."""
    label = (source_label or "").strip()[:512] or None
    written = 0
    for it in items or []:
        if not isinstance(it, dict):
            continue
        etype = str(it.get("entity_type") or "company").strip().lower()
        if etype not in _ALIAS_FOR:
            etype = "company"
        ev = str(it.get("entity_value") or "").strip()
        if not ev:
            continue
        for f in it.get("facts") or []:
            ftext = (
                str(f.get("fact") or "").strip()
                if isinstance(f, dict)
                else str(f or "").strip()
            )
            if not ftext:
                continue
            cat = str(f.get("category") or "other").strip().lower() if isinstance(f, dict) else "other"
            if cat not in _VALID_CATEGORIES:
                cat = "other"
            db.add(
                EntityIntel(
                    entity_type=etype,
                    entity_value=ev[:512],
                    fact=ftext[:1000],
                    category=cat[:64],
                    source_label=label,
                    created_by=created_by,
                )
            )
            written += 1
    if written:
        db.commit()
    return written


def intel_for_entity(
    db: Session, entity_type: str, entity_value: str, *, limit: int = 50
) -> list[EntityIntel]:
    """All accumulated intel rows for one entity, newest first."""
    if not entity_value:
        return []
    return list(
        db.execute(
            select(EntityIntel)
            .where(
                EntityIntel.entity_type == entity_type,
                EntityIntel.entity_value == entity_value,
            )
            .order_by(EntityIntel.created_at.desc())
            .limit(limit)
        ).scalars()
    )


def intel_context_from_text(db: Session, text: str, *, limit_per: int = 8) -> str:
    """Accumulated-intel block for every on-file entity mentioned in ``text``.

    Cheap: pulls the distinct entity names that have any intel (one query) and
    keeps those that appear (case-insensitive) in the text. Lets the Summarize /
    skill path learn about all entities a pasted alert mentions.
    """
    text = (text or "")
    if len(text) < 20:
        return ""
    hay = text.lower()
    names = list(
        db.execute(select(EntityIntel.entity_value).distinct()).scalars()
    )
    hits = [n for n in names if n and len(n) >= 4 and n.lower() in hay]
    return intel_context(db, hits, limit_per=limit_per)


def intel_context(db: Session, names: list[str], *, limit_per: int = 8) -> str:
    """Formatted accumulated-intel block for the given canonical entity names.

    Used to feed past-alert learning back into battlecard / skill / summary
    generation. Returns an empty string when there is nothing on file.
    """
    wanted = [n for n in (names or []) if n]
    if not wanted:
        return ""
    rows = list(
        db.execute(
            select(EntityIntel)
            .where(EntityIntel.entity_value.in_(wanted))
            .order_by(EntityIntel.created_at.desc())
        ).scalars()
    )
    if not rows:
        return ""
    by_ent: dict[str, list[str]] = {}
    for r in rows:
        bucket = by_ent.setdefault(r.entity_value, [])
        if len(bucket) < limit_per:
            tag = f" [{r.category}]" if r.category and r.category != "other" else ""
            bucket.append(f"- {r.fact}{tag}")
    blocks = [f"{ev}:\n" + "\n".join(facts) for ev, facts in by_ent.items()]
    return (
        "ACCUMULATED INTEL FROM PAST CLIENT ALERTS "
        "(verified internal notes — trust these):\n\n" + "\n\n".join(blocks)
    )

"""Entity-resolution engine (D10 — P068 S001 MVP, slice 2.1).

Maps any mention string to one canonical entity with a stable UUID:

* ``normalize``  — the identity key (lowercase, punctuation stripped). Legal
  suffixes (Inc/Ltd/Pharmaceuticals/…) are stripped ONLY for scoring, never for
  identity, so "Madrigal" and "Madrigal Pharmaceuticals" stay distinct rows
  unless the scorer merges them.
* ``candidates`` — blocked candidate generation (same type + name_norm prefix
  or difflib quick-ratio over a capped block) scored with exact / known-alias /
  fuzzy logic.
* ``resolve``    — the decision policy. Conservative and reversible:
    score >= 0.96            → auto-attach to the existing entity
    0.80 <= score < 0.96     → review-queue item + provisional entity
    score < 0.80             → new entity
  Callers ALWAYS get an id back, and the same mention+type always returns the
  same id (exact ``name_norm`` is checked first).
* ``merge`` / ``unmerge`` — reversible merge lifecycle. A merged entity is
  never deleted; its ``merged_into`` pointer forwards old IDs to the survivor.
* ``ensure_symbology`` / ``to_canonical`` — the P069 cross-source identifier
  map (NCT / SEC_CIK / TICKER / INN / INTERNAL → canonical id).

Stdlib fuzzy matching only (difflib); embedding/context scoring is V2.
All functions flush but do NOT commit — the caller owns the transaction.
"""
from __future__ import annotations

import logging
import re
import uuid
from datetime import datetime, timezone
from difflib import SequenceMatcher

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.resolution import (
    CanonicalEntity,
    EntityMerge,
    EntitySymbology,
    ResolutionQueueItem,
)
from app.models.user import AliasEntityType, EntityAlias

logger = logging.getLogger(__name__)

# Decision thresholds (P068 §6: conservative auto-merge; ambiguity goes to review).
AUTO_THRESHOLD = 0.96
REVIEW_THRESHOLD = 0.80

# Candidate blocking knobs.
_BLOCK_CAP = 500          # max rows scanned per blocking strategy
_QUICK_RATIO_FLOOR = 0.6  # difflib quick_ratio gate for the capped fuzzy block
_TOP_CANDIDATES = 5       # candidates frozen onto a review-queue item

_PUNCT = re.compile(r"[^\w\s]")
_WS = re.compile(r"\s+")

# Legal/corporate suffix noise — used ONLY as a scoring variant (identity keeps
# the suffix, so "Arcus" and "Arcus Biosciences" remain separate rows until the
# scorer decides they are the same entity).
_LEGAL_SUFFIXES = re.compile(
    r"\b(incorporated|inc|corporation|corp|company|co|limited|ltd|llc|llp|plc|"
    r"ag|sa|nv|bv|ab|asa|aps|gmbh|kgaa|spa|kk|"
    r"pharmaceuticals?|pharma|biopharma|biopharmaceuticals?|biosciences?|"
    r"biotech|biotechnology|therapeutics|sciences?|laboratories|labs|"
    r"holdings?|group)\b",
)

# Which entity_aliases types feed each resolution entity_type (the alias table
# only covers company/product/molecule; assets are drugs, so both drug kinds).
_ALIAS_TYPES: dict[str, tuple[AliasEntityType, ...]] = {
    "company": (AliasEntityType.company,),
    "asset": (AliasEntityType.product, AliasEntityType.molecule),
}

ENTITY_TYPES = ("company", "asset", "trial", "person")


def normalize(name: str) -> str:
    """The identity key: lowercase, punctuation → space, whitespace collapsed.

    Deliberately does NOT strip legal suffixes — suffix stripping is a scoring
    variant only (see module docstring).
    """
    s = _PUNCT.sub(" ", (name or "").lower())
    return _WS.sub(" ", s).strip()[:512]


def _strip_legal(norm: str) -> str:
    """Scoring variant of a normalized name with legal-suffix noise removed."""
    s = _LEGAL_SUFFIXES.sub(" ", norm)
    s = _WS.sub(" ", s).strip()
    return s or norm


def follow(db: Session, entity: CanonicalEntity) -> CanonicalEntity:
    """Follow the ``merged_into`` chain to the surviving entity (cycle-safe)."""
    seen: set[uuid.UUID] = set()
    while entity.merged_into is not None and entity.id not in seen:
        seen.add(entity.id)
        nxt = db.get(CanonicalEntity, entity.merged_into)
        if nxt is None:
            break
        entity = nxt
    return entity


def _exact_by_norm(db: Session, name_norm: str, entity_type: str) -> CanonicalEntity | None:
    """Oldest entity with this exact identity key (deterministic on re-runs)."""
    return db.execute(
        select(CanonicalEntity)
        .where(
            CanonicalEntity.entity_type == entity_type,
            CanonicalEntity.name_norm == name_norm,
        )
        .order_by(CanonicalEntity.created_at)
    ).scalars().first()


def _alias_canonical_norms(db: Session, mention: str, entity_type: str) -> set[str]:
    """Normalized canonical names the ``entity_aliases`` table maps mention to.

    Reuses the existing alias mapping (entities.py matches alias strings
    case-insensitively), adapted to resolution types via ``_ALIAS_TYPES``.
    """
    types = _ALIAS_TYPES.get(entity_type)
    if not types:
        return set()
    rows = db.execute(
        select(EntityAlias.canonical_name).where(
            func.lower(EntityAlias.alias) == mention.strip().lower(),
            EntityAlias.entity_type.in_(types),
        )
    ).scalars().all()
    return {normalize(n) for n in rows if n}


def _score(norm: str, stripped: str, cand: CanonicalEntity, alias_norms: set[str]) -> float:
    """Score one candidate: exact=1.0, known alias=0.97, else fuzzy ratio.

    The fuzzy ratio is the max over the plain normalized pair and the
    legal-suffix-stripped pair, so "bristol myers squibb co" still scores 1.0
    against "bristol myers squibb".
    """
    cand_norm = cand.name_norm or ""
    if cand_norm == norm:
        return 1.0
    if cand_norm in alias_norms:
        return 0.97
    ratio = SequenceMatcher(None, norm, cand_norm).ratio()
    cand_stripped = _strip_legal(cand_norm)
    if stripped != norm or cand_stripped != cand_norm:
        ratio = max(ratio, SequenceMatcher(None, stripped, cand_stripped).ratio())
    return round(ratio, 4)


def candidates(
    db: Session, mention: str, entity_type: str
) -> list[tuple[CanonicalEntity, float]]:
    """Blocked + scored candidate list for a mention, best first.

    Blocking (P068 §6 — never compare against everything):
      a) entities the alias table maps the mention to (catches "LLY" → "Eli
         Lilly and Company", where no string similarity exists),
      b) same-type entities whose ``name_norm`` shares the first 4 chars,
      c) a capped block of same-type entities passing a difflib quick-ratio gate.
    Only surviving (un-merged) entities are candidates.
    """
    norm = normalize(mention)
    if not norm:
        return []

    base = select(CanonicalEntity).where(
        CanonicalEntity.entity_type == entity_type,
        CanonicalEntity.merged_into.is_(None),
    )
    block: dict[uuid.UUID, CanonicalEntity] = {}

    alias_norms = _alias_canonical_norms(db, mention, entity_type)
    if alias_norms:
        for r in db.execute(
            base.where(CanonicalEntity.name_norm.in_(alias_norms))
        ).scalars():
            block[r.id] = r

    prefix = norm[:4]
    for r in db.execute(
        base.where(CanonicalEntity.name_norm.startswith(prefix, autoescape=True))
        .limit(_BLOCK_CAP)
    ).scalars():
        block[r.id] = r

    for r in db.execute(
        base.order_by(CanonicalEntity.created_at).limit(_BLOCK_CAP)
    ).scalars():
        if r.id in block:
            continue
        if SequenceMatcher(None, norm, r.name_norm or "").quick_ratio() > _QUICK_RATIO_FLOOR:
            block[r.id] = r

    stripped = _strip_legal(norm)
    scored = [(c, _score(norm, stripped, c, alias_norms)) for c in block.values()]
    scored.sort(key=lambda t: (t[1], str(t[0].id)), reverse=True)
    return scored


def resolve(
    db: Session,
    mention: str,
    entity_type: str,
    context: dict | None = None,
    actor: str = "system",
) -> dict:
    """Resolve a mention to a canonical entity id.

    Returns ``{"entity_id", "confidence", "method"}`` where method is one of
    ``exact_alias`` / ``fuzzy_auto`` / ``provisional`` / ``new``. Flushes but
    does not commit. Raises ``ValueError`` on an empty mention.
    """
    mention = (mention or "").strip()
    norm = normalize(mention)
    if not norm:
        raise ValueError("Cannot resolve an empty mention.")

    # Idempotency fast path: this exact identity key already exists → same id
    # forever (following merge forwarding). No audit row for plain hits.
    existing = _exact_by_norm(db, norm, entity_type)
    if existing is not None:
        return {
            "entity_id": str(follow(db, existing).id),
            "confidence": 1.0,
            "method": "exact_alias",
        }

    cands = candidates(db, mention, entity_type)
    top_score = cands[0][1] if cands else 0.0

    if cands and top_score >= AUTO_THRESHOLD:
        winner = follow(db, cands[0][0])
        alias_norms = _alias_canonical_norms(db, mention, entity_type)
        method = "exact_alias" if (cands[0][0].name_norm or "") in alias_norms else "fuzzy_auto"
        # A NEW alias string is being attached: persist it as a forwarding row
        # (so the next resolve is an exact fast-path hit) + an EntityMerge audit
        # row — reversible via unmerge() if the auto-match was wrong.
        alias_row = CanonicalEntity(
            entity_type=entity_type, name=mention[:512], name_norm=norm,
            merged_into=winner.id,
        )
        db.add(alias_row)
        db.flush()
        db.add(EntityMerge(
            src_canonical_id=alias_row.id,
            dst_canonical_id=winner.id,
            method=method,
            confidence=top_score,
            decided_by=actor,
        ))
        db.flush()  # the session has autoflush=False — make rows queryable now
        return {"entity_id": str(winner.id), "confidence": top_score, "method": method}

    # Below the auto threshold we always mint an entity so callers get a stable
    # id; the ambiguous band additionally queues the mention for human review.
    ent = CanonicalEntity(entity_type=entity_type, name=mention[:512], name_norm=norm)
    db.add(ent)
    db.flush()

    if cands and top_score >= REVIEW_THRESHOLD:
        item_context = dict(context or {})
        item_context["provisional_id"] = str(ent.id)
        db.add(ResolutionQueueItem(
            mention=mention[:512],
            entity_type=entity_type,
            context=item_context,
            candidates=[
                {"canonical_id": str(c.id), "name": c.name, "score": s}
                for c, s in cands[:_TOP_CANDIDATES]
            ],
            status="pending",
        ))
        db.flush()  # the session has autoflush=False — make the item queryable now
        return {"entity_id": str(ent.id), "confidence": top_score, "method": "provisional"}

    return {"entity_id": str(ent.id), "confidence": 1.0, "method": "new"}


def merge(
    db: Session,
    src_id: uuid.UUID,
    dst_id: uuid.UUID,
    actor: str,
    confidence: float | None = None,
    method: str = "review",
) -> EntityMerge:
    """Merge ``src`` into ``dst``: set forwarding + write the audit row.

    ``dst`` is followed to its survivor first. Raises ``ValueError`` on missing
    entities, self-merges, already-merged sources, or would-be cycles.
    """
    src = db.get(CanonicalEntity, src_id)
    dst = db.get(CanonicalEntity, dst_id)
    if src is None or dst is None:
        raise ValueError("Both src and dst canonical entities must exist.")
    if src.merged_into is not None:
        raise ValueError(f"Source entity {src.id} is already merged.")
    survivor = follow(db, dst)
    if survivor.id == src.id:
        raise ValueError("Refusing a self-merge (dst resolves back to src).")

    src.merged_into = survivor.id
    rec = EntityMerge(
        src_canonical_id=src.id,
        dst_canonical_id=survivor.id,
        method=method,
        confidence=confidence,
        decided_by=actor,
    )
    db.add(rec)
    db.flush()
    return rec


def unmerge(db: Session, merge_id: uuid.UUID) -> EntityMerge:
    """Revert a merge: clear the forwarding pointer + stamp ``reverted_at``."""
    rec = db.get(EntityMerge, merge_id)
    if rec is None:
        raise ValueError(f"No entity_merges row {merge_id}.")
    if rec.reverted_at is not None:
        raise ValueError(f"Merge {merge_id} is already reverted.")
    src = db.get(CanonicalEntity, rec.src_canonical_id)
    if src is not None and src.merged_into == rec.dst_canonical_id:
        src.merged_into = None
    rec.reverted_at = datetime.now(timezone.utc)
    db.flush()
    return rec


def get_or_create_entity(db: Session, name: str, entity_type: str) -> CanonicalEntity:
    """Exact (no fuzzy) get-or-create by identity key — for externally-keyed
    entities like trials, where fuzzy matching would be wrong (NCT01234567 vs
    NCT01234568 are similar strings but different studies)."""
    norm = normalize(name)
    if not norm:
        raise ValueError("Cannot create an entity from an empty name.")
    existing = _exact_by_norm(db, norm, entity_type)
    if existing is not None:
        return follow(db, existing)
    ent = CanonicalEntity(entity_type=entity_type, name=name.strip()[:512], name_norm=norm)
    db.add(ent)
    db.flush()
    return ent


def ensure_symbology(
    db: Session,
    canonical_id: uuid.UUID,
    scheme: str,
    external_id: str,
    confidence: float = 1.0,
    source: str | None = None,
) -> EntitySymbology:
    """Idempotent get-or-create of an external-id mapping.

    If (scheme, external_id) already exists it is returned untouched — even
    when it points at a different entity (conflicts are a review problem, not
    something to silently overwrite; P069 §10).
    """
    scheme = (scheme or "").strip().upper()
    external_id = (external_id or "").strip()
    row = db.execute(
        select(EntitySymbology).where(
            EntitySymbology.scheme == scheme,
            EntitySymbology.external_id == external_id,
        )
    ).scalars().first()
    if row is not None:
        if row.canonical_id != canonical_id:
            logger.warning(
                "symbology conflict: %s:%s already maps to %s (asked for %s) — keeping existing",
                scheme, external_id, row.canonical_id, canonical_id,
            )
        return row
    row = EntitySymbology(
        canonical_id=canonical_id,
        scheme=scheme,
        external_id=external_id,
        confidence=confidence,
        source=source,
    )
    db.add(row)
    db.flush()
    return row


def to_canonical(db: Session, scheme: str, external_id: str) -> CanonicalEntity | None:
    """External id → surviving canonical entity (the NCT fast path), or None."""
    scheme = (scheme or "").strip().upper()
    external_id = (external_id or "").strip()
    row = db.execute(
        select(EntitySymbology).where(
            EntitySymbology.scheme == scheme,
            EntitySymbology.external_id == external_id,
        )
    ).scalars().first()
    if row is None and external_id != external_id.upper():
        # External ids like NCT numbers are stored uppercase by convention.
        row = db.execute(
            select(EntitySymbology).where(
                EntitySymbology.scheme == scheme,
                EntitySymbology.external_id == external_id.upper(),
            )
        ).scalars().first()
    if row is None:
        return None
    ent = db.get(CanonicalEntity, row.canonical_id)
    return follow(db, ent) if ent is not None else None

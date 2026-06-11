"""Trial → entity knowledge-graph linking + competes_with inference (slice 2.2).

D11 P075 S012 (trial-entity linking) and D10 P073 S007 (edge inference):

* ``build_trial_graph``   — for every ``landscape_trials`` row, upsert a
  ``trial`` node plus its ``company`` / ``asset`` / ``person`` neighbors and
  the ``sponsored_by`` / ``studies`` / ``investigates`` edges, all carrying
  ``{"source": "ct_gov"}`` provenance. Sponsor/asset names are canonicalized
  through the slice-2.1 resolver (``app.resolution.resolve``) before they
  become nodes, so "Madrigal Pharmaceuticals, Inc." and "Madrigal
  Pharmaceuticals" land on ONE node; the canonical UUID rides along in node
  meta as ``canonical_id``. Generic non-asset arms (placebo / standard of
  care / lifestyle / diet) are never force-linked (S012 §10).
* ``infer_competes_with`` — derive (asset)-[competes_with]-(asset) edges from
  structure: shared indication (via their trials) ∧ same MoA class ∧ max
  phase_rank within ±1. Written single-direction (endpoints sorted by node
  key), flagged ``{"inferred": true}`` with a human-readable rationale, and
  fan-out capped per asset (S007 — top-N strongest partners by
  shared-indication trial count, mutual, so no asset ever exceeds the cap).
  Pairs that stop qualifying are bi-temporally retracted
  (``t_invalid = now``), never deleted; a pair that re-qualifies later gets a
  fresh edge row with a new validity interval.

Both passes are incremental + idempotent through the ``GraphStore`` seam
(get-or-create on ``(node_type, key)`` / live ``src + dst + rel_type``): a
second run creates zero new rows. Unlike ``app.graph.build`` (full
clear-and-rebuild) this composes with whatever graph already exists, so it
runs on every landscape sync. Commits on success; callers guard with
try/except + rollback (same contract as the sync's resolution pass).
"""
from __future__ import annotations

import logging
import re
import uuid
from datetime import date, datetime, time, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.graph.store import GraphStore, get_store
from app.models.intelligence import LandscapeTrial, TrialInvestigator
from app.models.resolution import CanonicalEntity
from app.moa import MOA_OTHER
from app.resolution import resolve

logger = logging.getLogger(__name__)

# Generic trial-arm names that are NOT assets — never force-link (S012 §10).
_NON_ASSET_RE = re.compile(
    r"\b(placebo|standard[\s-]of[\s-]care|soc|sham|usual care|lifestyle|diet|dietary)\b",
    re.IGNORECASE,
)

_PROVENANCE = {"source": "ct_gov"}


def is_linkable_asset(name: str | None) -> bool:
    """False for placebo / standard-of-care-ish arm names (non-assets)."""
    low = (name or "").strip().lower()
    return bool(low) and not _NON_ASSET_RE.search(low)


def _to_dt(d: date | datetime | None) -> datetime | None:
    if d is None:
        return None
    if isinstance(d, datetime):
        return d if d.tzinfo else d.replace(tzinfo=timezone.utc)
    return datetime.combine(d, time.min, tzinfo=timezone.utc)


def _meta(**kw) -> dict:
    """Meta dict without ``None`` values (so merges never clobber real data)."""
    return {k: v for k, v in kw.items() if v is not None}


class _CanonicalCache:
    """Memoized mention → surviving ``CanonicalEntity`` (one resolve per string)."""

    def __init__(self, db: Session) -> None:
        self._db = db
        self._seen: dict[tuple[str, str], CanonicalEntity | None] = {}

    def get(self, mention: str | None, entity_type: str) -> CanonicalEntity | None:
        mention = (mention or "").strip()
        if not mention:
            return None
        key = (entity_type, mention.lower())
        if key not in self._seen:
            try:
                res = resolve(self._db, mention, entity_type)
                self._seen[key] = self._db.get(
                    CanonicalEntity, uuid.UUID(res["entity_id"])
                )
            except ValueError:
                self._seen[key] = None
        return self._seen[key]


def _asset_node(
    db: Session, store: GraphStore, cache: _CanonicalCache, t: LandscapeTrial
) -> str | None:
    """Resolve a trial's asset_norm to its canonical asset node id (or None)."""
    if not t.asset_norm or not is_linkable_asset(t.asset_norm):
        return None
    ent = cache.get(t.asset_norm, "asset")
    if ent is None:
        return None
    return store.upsert_node(
        db, "asset", ent.name, t.asset or ent.name,
        _meta(canonical_id=str(ent.id), moa_class=t.moa_class),
    )


def build_trial_graph(db: Session, store: GraphStore | None = None) -> dict[str, int]:
    """Link every landscape trial into the knowledge graph (idempotent).

    Returns ``{"trials", "assets", "companies", "investigators"}`` as distinct
    nodes touched plus ``"edges"`` as edges *created this run* — so a re-run
    reporting ``edges: 0`` is the idempotency proof. Commits on success.
    """
    store = store or get_store()
    cache = _CanonicalCache(db)
    touched: dict[str, set[str]] = {"trial": set(), "asset": set(), "company": set(), "person": set()}
    new_edges = 0
    trial_ids: dict[str, str] = {}  # nct lower → trial node id

    for t in db.execute(select(LandscapeTrial)).scalars().all():
        if not t.nct_id:
            continue
        start = _to_dt(t.start_date)
        trial_id = store.upsert_node(
            db, "trial", t.nct_id, (t.title or "").strip()[:240] or t.nct_id,
            _meta(phase=t.phase, phase_rank=t.phase_rank, status=t.status,
                  indication=t.indication, url=t.url),
        )
        touched["trial"].add(trial_id)
        trial_ids[t.nct_id.strip().lower()] = trial_id

        asset_id = _asset_node(db, store, cache, t)
        if asset_id is not None:
            touched["asset"].add(asset_id)
            _, created = store.get_or_create_edge(
                db, trial_id, asset_id, "studies", t_event=start, meta=dict(_PROVENANCE)
            )
            new_edges += created

        company = cache.get(t.sponsor_norm, "company")
        if company is not None:
            company_id = store.upsert_node(
                db, "company", company.name, t.sponsor_raw or company.name,
                {"canonical_id": str(company.id)},
            )
            touched["company"].add(company_id)
            _, created = store.get_or_create_edge(
                db, trial_id, company_id, "sponsored_by", t_event=start,
                meta=dict(_PROVENANCE),
            )
            new_edges += created

    for iv in db.execute(select(TrialInvestigator)).scalars().all():
        trial_id = trial_ids.get((iv.nct_id or "").strip().lower())
        if trial_id is None or not iv.name_norm:
            continue
        person_id = store.upsert_node(
            db, "person", iv.name_norm, iv.name or iv.name_norm,
            _meta(affiliation=iv.affiliation, role=iv.role),
        )
        touched["person"].add(person_id)
        _, created = store.get_or_create_edge(
            db, person_id, trial_id, "investigates", meta=dict(_PROVENANCE)
        )
        new_edges += created

    db.commit()
    return {
        "trials": len(touched["trial"]),
        "assets": len(touched["asset"]),
        "companies": len(touched["company"]),
        "investigators": len(touched["person"]),
        "edges": new_edges,
    }


def infer_competes_with(
    db: Session, cap_per_asset: int = 12, store: GraphStore | None = None
) -> int:
    """Derive (asset)-[competes_with]-(asset) edges; returns edges created.

    Rule (S007 MVP): two assets compete when their trials share an indication
    AND the same MoA class (``Other / undisclosed`` never counts as "same")
    AND their max phase_ranks are within ±1. Pair strength = the two assets'
    trial counts in the shared indication; each asset keeps only its
    ``cap_per_asset`` strongest partners (mutual top-N, so the cap is a hard
    fan-out bound). Previously inferred pairs that no longer qualify are
    invalidated (``t_invalid = now``). Idempotent; commits on success.
    """
    store = store or get_store()
    cache = _CanonicalCache(db)

    # 1. Per-asset facts from the landscape (linkable, resolved assets only).
    node_key: dict[str, str] = {}                     # node id → kg key (sort order)
    max_phase: dict[str, int] = {}                    # node id → max phase_rank
    ind_trials: dict[str, dict[str, int]] = {}        # node id → {indication: n trials}
    groups: dict[tuple[str, str], set[str]] = {}      # (indication, moa) → node ids
    rows = db.execute(
        select(LandscapeTrial).where(LandscapeTrial.asset_norm.isnot(None))
    ).scalars().all()
    for t in rows:
        nid = _asset_node(db, store, cache, t)
        if nid is None:
            continue
        ent = cache.get(t.asset_norm, "asset")
        node_key[nid] = (ent.name or "").strip().lower()
        max_phase[nid] = max(max_phase.get(nid, 0), t.phase_rank or 0)
        if t.indication:
            counts = ind_trials.setdefault(nid, {})
            counts[t.indication] = counts.get(t.indication, 0) + 1
            if t.moa_class and t.moa_class != MOA_OTHER:
                groups.setdefault((t.indication, t.moa_class), set()).add(nid)

    # 2. Candidate pairs (single direction: endpoints sorted by node key).
    cands: dict[tuple[str, str], dict] = {}
    for (ind, moa), members in groups.items():
        ms = sorted(members, key=lambda n: (node_key[n], n))
        for i, a in enumerate(ms):
            for b in ms[i + 1:]:
                if abs(max_phase[a] - max_phase[b]) > 1:
                    continue
                strength = (ind_trials[a].get(ind, 0) + ind_trials[b].get(ind, 0))
                rec = cands.get((a, b))
                if rec is None or strength > rec["strength"]:
                    cands[(a, b)] = {"strength": strength, "indication": ind, "moa": moa}

    # 3. Cap fan-out: keep a pair only when it ranks in BOTH endpoints' top-N.
    per_node: dict[str, list[tuple[int, tuple[str, str]]]] = {}
    for pk, rec in cands.items():
        for n in pk:
            per_node.setdefault(n, []).append((rec["strength"], pk))
    allowed: dict[str, set[tuple[str, str]]] = {}
    for n, lst in per_node.items():
        lst.sort(key=lambda sp: (-sp[0], node_key[sp[1][0]], node_key[sp[1][1]]))
        allowed[n] = {pk for _, pk in lst[:cap_per_asset]}
    desired = {
        pk: rec for pk, rec in cands.items()
        if pk in allowed[pk[0]] and pk in allowed[pk[1]]
    }

    # 4. Bi-temporal reconcile: retract inferred pairs that stopped qualifying…
    live_inferred = [
        e for e in store.live_edges(db, "competes_with")
        if (e.get("meta") or {}).get("inferred")
    ]
    desired_pairs = {frozenset(pk) for pk in desired}
    stale = [
        e["id"] for e in live_inferred
        if frozenset((e["src_id"], e["dst_id"])) not in desired_pairs
    ]
    invalidated = store.invalidate_edges(db, stale)

    # 5. …and create the missing qualifiers (a live edge in either direction —
    #    including the full builder's non-inferred competes_with — satisfies it).
    now = datetime.now(timezone.utc)
    created = 0
    for (a, b), rec in desired.items():
        _, was_created = store.get_or_create_edge(
            db, a, b, "competes_with", t_valid=now, symmetric=True,
            meta={
                "inferred": True,
                "rationale": (
                    f"shared indication {rec['indication']} + MoA {rec['moa']}"
                    " + comparable phase"
                ),
                "indication": rec["indication"],
                "moa_class": rec["moa"],
                "source": "inference",
            },
        )
        created += was_created

    db.commit()
    if invalidated:
        logger.info("competes_with inference: %d edges invalidated", invalidated)
    return created

"""Graph-memory builder — assemble the knowledge graph from existing data.

P0 builds from the structured spine the platform already maintains, so the graph
is grounded in real records (no new ingestion):

* ``landscape_trials``     → trial / asset / company / moa_class / indication nodes
                             + develops / sponsored_by / studies / has_moa /
                             for_indication edges (t_event = trial start date).
* ``trial_investigators``  → person nodes + investigates edges.
* ``catalysts``            → catalyst nodes + read_out / event edges
                             (t_event = the dated catalyst).
* same-mechanism assets    → competes_with edges (bounded per MoA×indication).
* corpus mention counts     → asset-node ``corpus_mentions`` meta (news buzz).

P0 does a full rebuild (clear → bulk insert) for simplicity and correctness;
``t_event`` still carries the real event date so the bi-temporal "as-of" query
works. Incremental, invalidation-based updates are a later refinement.
"""
from __future__ import annotations

import uuid
from datetime import date, datetime, time, timezone
from itertools import combinations
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.graph.store import GraphStore, get_store
from app.models.article import ArticleEntity, EntityType
from app.models.intelligence import Catalyst, LandscapeTrial, TrialInvestigator
from app.moa import MOA_OTHER
from app.sponsor_class import is_industry_sponsor

_COMPETES_GROUP_CAP = 10  # don't fully-connect huge same-MoA groups
_MARKET_CAP = 12  # leading same-indication assets to wire as market competitors


def _to_dt(d: date | datetime | None) -> datetime | None:
    if d is None:
        return None
    if isinstance(d, datetime):
        return d if d.tzinfo else d.replace(tzinfo=timezone.utc)
    return datetime.combine(d, time.min, tzinfo=timezone.utc)


def _corpus_counts(db: Session) -> dict[str, int]:
    """``{normalized_value_lower: distinct_article_count}`` for product+molecule entities."""
    cnt = func.count(func.distinct(ArticleEntity.article_id))
    rows = db.execute(
        select(ArticleEntity.normalized_value, cnt)
        .where(ArticleEntity.entity_type.in_([EntityType.product, EntityType.molecule]))
        .where(ArticleEntity.normalized_value.isnot(None))
        .group_by(ArticleEntity.normalized_value)
    ).all()
    return {(r[0] or "").lower().strip(): r[1] for r in rows}


def _match_corpus(asset: str, corpus: dict[str, int]) -> int:
    a = (asset or "").lower().strip()
    if not a:
        return 0
    if a in corpus:
        return corpus[a]
    best = 0
    for name, c in corpus.items():
        if name and (name in a or a in name):
            best = max(best, c)
    return best


def _is_real_asset_name(name: str | None) -> bool:
    """Heuristic: a drug/asset name, not a trial-arm description or generic combo.

    Filters out the upstream noise that contaminates the landscape (mis-tagged HIV
    regimens, 'Patients receiving curcumin…' arm descriptions, 'X + Y' combos) so a
    director's competitor list stays clean. Conservative — only drops obvious junk.
    """
    n = (name or "").strip()
    if not n or len(n) > 48:
        return False
    low = n.lower()
    bad = (" per ", "/day", " day", "patients", "placebo", "receiving", "extraction", " + ")
    return not any(x in low for x in bad)


class _Builder:
    """Accumulates nodes/edges in memory, deduped by stable keys, then bulk-loads."""

    def __init__(self) -> None:
        self._nodes: dict[tuple[str, str], dict[str, Any]] = {}
        self._edges: dict[str, dict[str, Any]] = {}

    def node(self, node_type: str, key: str, label: str, meta: dict | None = None) -> uuid.UUID:
        k = (node_type, (key or "").strip().lower())
        existing = self._nodes.get(k)
        if existing:
            if meta:  # merge in any new props on repeat sightings
                existing["meta"] = {**(existing.get("meta") or {}), **meta}
            return existing["id"]
        nid = uuid.uuid4()
        self._nodes[k] = {
            "id": nid,
            "node_type": node_type,
            "key": (key or "").strip().lower(),
            "label": label or key,
            "meta": meta or {},
        }
        return nid

    def edge(
        self,
        src: uuid.UUID,
        dst: uuid.UUID,
        rel: str,
        *,
        t_event: datetime | None = None,
        weight: float = 1.0,
        meta: dict | None = None,
    ) -> None:
        if src == dst:
            return
        dedup = f"{rel}:{src}->{dst}"
        if dedup in self._edges:
            return
        self._edges[dedup] = {
            "id": uuid.uuid4(),
            "src_id": src,
            "dst_id": dst,
            "rel_type": rel,
            "weight": weight,
            "t_event": t_event,
            "t_valid": t_event,   # believed true since it happened
            "t_invalid": None,
            "meta": meta or {},
            "dedup_key": dedup,
        }

    @property
    def nodes(self) -> list[dict[str, Any]]:
        return list(self._nodes.values())

    @property
    def edges(self) -> list[dict[str, Any]]:
        return list(self._edges.values())


def build_graph(db: Session, store: GraphStore | None = None) -> dict[str, int]:
    """Full rebuild of the knowledge graph from current platform data."""
    store = store or get_store()
    b = _Builder()
    corpus = _corpus_counts(db)

    trials = db.execute(select(LandscapeTrial)).scalars().all()
    # collect same-mechanism asset groups for competes_with
    moa_groups: dict[tuple[str, str], set[uuid.UUID]] = {}
    # collect same-indication assets for market-competition competes_with
    # (asset_nid -> [max_phase_rank, max_corpus_mentions, industry_any, known_moa_any])
    ind_assets: dict[str, dict[uuid.UUID, list]] = {}

    for t in trials:
        start = _to_dt(t.start_date)
        trial_nid = b.node(
            "trial", t.nct_id, t.nct_id,
            {
                "phase": t.phase, "phase_rank": t.phase_rank, "status": t.status,
                "indication": t.indication, "moa_class": t.moa_class,
                "primary_completion_date": t.primary_completion_date.isoformat()
                if t.primary_completion_date else None,
                "enrollment": t.enrollment, "url": t.url,
            },
        )
        asset_nid = None
        mentions = 0
        if t.asset_norm:
            mentions = _match_corpus(t.asset or t.asset_norm, corpus)
            asset_nid = b.node(
                "asset", t.asset_norm, t.asset or t.asset_norm,
                {"moa_class": t.moa_class, "max_phase_rank": t.phase_rank or 0,
                 "corpus_mentions": mentions},
            )
            b.edge(trial_nid, asset_nid, "studies", t_event=start)
        if t.sponsor_raw:
            comp_key = (t.sponsor_norm or t.sponsor_raw)
            comp_nid = b.node("company", comp_key, t.sponsor_raw)
            b.edge(trial_nid, comp_nid, "sponsored_by", t_event=start)
            if asset_nid is not None:
                b.edge(comp_nid, asset_nid, "develops", t_event=start)
        if asset_nid is not None and t.moa_class and t.moa_class != MOA_OTHER:
            moa_nid = b.node("moa_class", t.moa_class, t.moa_class)
            b.edge(asset_nid, moa_nid, "has_moa")
        if asset_nid is not None and t.indication:
            ind_nid = b.node("indication", t.indication, t.indication)
            b.edge(asset_nid, ind_nid, "for_indication")
        # remember the asset for competitive grouping
        if asset_nid is not None and t.moa_class and t.moa_class != MOA_OTHER:
            moa_groups.setdefault((t.moa_class, t.indication or "—"), set()).add(asset_nid)
        # remember the asset for market (same-indication) competition
        if asset_nid is not None and t.indication and _is_real_asset_name(t.asset or t.asset_norm):
            rank = t.phase_rank or 0
            known_moa = bool(t.moa_class and t.moa_class != MOA_OTHER)
            industry = is_industry_sponsor([t.sponsor_raw]) if t.sponsor_raw else False
            rec = ind_assets.setdefault(t.indication, {}).get(asset_nid)
            if rec is None:
                ind_assets[t.indication][asset_nid] = [rank, mentions, industry, known_moa]
            else:
                rec[0] = max(rec[0], rank)
                rec[1] = max(rec[1], mentions)
                rec[2] = rec[2] or industry
                rec[3] = rec[3] or known_moa

    # competes_with (mechanistic) — bounded, same MoA × indication
    for (_moa, _ind), members in moa_groups.items():
        if 2 <= len(members) <= _COMPETES_GROUP_CAP:
            for a, c in combinations(sorted(members, key=str), 2):
                b.edge(a, c, "competes_with", meta={"basis": "moa", "moa_class": _moa})

    # competes_with (market) — same indication, the leading competitive set. A
    # director treats every serious program in an indication as a competitor
    # regardless of mechanism, so the THR-β / incretin / FGF21 leaders in MASH all
    # show up on each other's "competes with" list. To keep that list to genuine
    # rivals (not academic repurposing of generics — metformin, pioglitazone,
    # curcumin…), require an INDUSTRY sponsor + Phase 2+ + a real mechanism or news
    # coverage — the same competitive filter the Landscape tab applies. The MoA
    # edge above wins the dedup where both apply. Bounded to _MARKET_CAP leaders.
    for _ind, members in ind_assets.items():
        pool = [
            (nid, rec) for nid, rec in members.items()
            if rec[2] and rec[0] >= 2 and (rec[3] or rec[1] > 0)  # industry, P2+, real
        ]
        ranked = sorted(pool, key=lambda kv: (kv[1][0], kv[1][1]), reverse=True)
        top = [nid for nid, _rec in ranked[:_MARKET_CAP]]
        for a, c in combinations(sorted(top, key=str), 2):
            b.edge(a, c, "competes_with", meta={"basis": "indication", "indication": _ind})

    # investigators
    invs = db.execute(select(TrialInvestigator)).scalars().all()
    for iv in invs:
        person_nid = b.node(
            "person", iv.name_norm, iv.name,
            {"affiliation": iv.affiliation, "role": iv.role},
        )
        # link to the trial node if that trial is in the graph
        trial_key = ("trial", (iv.nct_id or "").strip().lower())
        if trial_key in b._nodes:
            b.edge(person_nid, b._nodes[trial_key]["id"], "investigates")

    # catalysts (forward-looking dated events)
    cats = db.execute(select(Catalyst)).scalars().all()
    for c in cats:
        cat_nid = b.node(
            "catalyst", f"cat:{c.id}", (c.title or "")[:140] or "catalyst",
            {"catalyst_type": c.catalyst_type, "event_date": c.event_date.isoformat()
             if c.event_date else None, "company": c.company, "asset": c.asset,
             "indication": c.indication, "url": c.url},
        )
        ev = _to_dt(c.event_date)
        rel = "read_out" if c.catalyst_type == "trial_readout" else "event"
        if c.asset:
            akey = ("asset", c.asset.strip().lower())
            if akey in b._nodes:
                b.edge(b._nodes[akey]["id"], cat_nid, rel, t_event=ev)
        if c.company:
            ckey = ("company", c.company.strip().lower())
            if ckey in b._nodes:
                b.edge(b._nodes[ckey]["id"], cat_nid, rel, t_event=ev)

    store.clear(db)
    store.bulk_insert_nodes(db, b.nodes)
    store.bulk_insert_edges(db, b.edges)
    return {"nodes": len(b.nodes), "edges": len(b.edges)}

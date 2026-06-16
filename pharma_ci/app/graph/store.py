"""GraphStore — the swap-seam over the knowledge-graph substrate.

Callers (the builder, the API, the future forecaster) only ever touch
``GraphStore``. The default ``PostgresTableStore`` keeps the graph in the
existing Postgres as the ``kg_nodes`` / ``kg_edges`` tables with recursive-join
neighborhood traversal — no new service, no custom image. When the graph
outgrows that, an ``AgeStore`` (Apache AGE, in-Postgres openCypher) or
``Neo4jStore`` can implement the same interface and ``get_store()`` switches
over, with zero changes to callers.
"""
from __future__ import annotations

import uuid
from abc import ABC, abstractmethod
from datetime import datetime, timezone
from typing import Any, Iterable

from sqlalchemy import and_, case, delete, func, or_, select
from sqlalchemy.orm import Session

from app.models.graph import KgEdge, KgNode


def _node_dict(n: KgNode) -> dict[str, Any]:
    return {
        "id": str(n.id),
        "node_type": n.node_type,
        "key": n.key,
        "label": n.label,
        "meta": n.meta or {},
    }


def _edge_dict(e: KgEdge) -> dict[str, Any]:
    return {
        "id": str(e.id),
        "src_id": str(e.src_id),
        "dst_id": str(e.dst_id),
        "rel_type": e.rel_type,
        "weight": e.weight,
        "t_event": e.t_event.isoformat() if e.t_event else None,
        "meta": e.meta or {},
    }


class GraphStore(ABC):
    """The substrate-agnostic graph interface."""

    @abstractmethod
    def clear(self, db: Session) -> None: ...

    @abstractmethod
    def bulk_insert_nodes(self, db: Session, nodes: list[dict[str, Any]]) -> None: ...

    @abstractmethod
    def bulk_insert_edges(self, db: Session, edges: list[dict[str, Any]]) -> None: ...

    # ── incremental writes (slice 2.2 trial-graph pass; flush, no commit) ────
    @abstractmethod
    def upsert_node(
        self,
        db: Session,
        node_type: str,
        key: str,
        label: str,
        meta: dict[str, Any] | None = None,
    ) -> str: ...

    @abstractmethod
    def get_or_create_edge(
        self,
        db: Session,
        src_id: str,
        dst_id: str,
        rel_type: str,
        *,
        t_event: datetime | None = None,
        t_valid: datetime | None = None,
        weight: float = 1.0,
        meta: dict[str, Any] | None = None,
        symmetric: bool = False,
    ) -> tuple[str, bool]: ...

    @abstractmethod
    def live_edges(self, db: Session, rel_type: str) -> list[dict[str, Any]]: ...

    @abstractmethod
    def invalidate_edges(
        self, db: Session, edge_ids: list[str], when: datetime | None = None
    ) -> int: ...

    @abstractmethod
    def stats(self, db: Session) -> dict[str, Any]: ...

    @abstractmethod
    def search(self, db: Session, q: str, limit: int = 20) -> list[dict[str, Any]]: ...

    @abstractmethod
    def neighborhood(
        self,
        db: Session,
        node_type: str | None,
        key: str | None,
        label: str | None = None,
        hops: int = 1,
        as_of: datetime | None = None,
        node_cap: int = 120,
    ) -> dict[str, Any]: ...


class PostgresTableStore(GraphStore):
    """In-Postgres implementation over ``kg_nodes`` / ``kg_edges``."""

    # ── writes (used by the builder; full rebuild for P0) ────────────────────
    def clear(self, db: Session) -> None:
        db.execute(delete(KgEdge))
        db.execute(delete(KgNode))
        db.commit()

    def bulk_insert_nodes(self, db: Session, nodes: list[dict[str, Any]]) -> None:
        if not nodes:
            return
        db.bulk_insert_mappings(KgNode, nodes)
        db.commit()

    def bulk_insert_edges(self, db: Session, edges: list[dict[str, Any]]) -> None:
        if not edges:
            return
        db.bulk_insert_mappings(KgEdge, edges)
        db.commit()

    # ── incremental writes (used by app.trial_graph; flush only — the caller
    #    owns the transaction, mirroring app.resolution) ───────────────────────
    def upsert_node(
        self,
        db: Session,
        node_type: str,
        key: str,
        label: str,
        meta: dict[str, Any] | None = None,
    ) -> str:
        """Get-or-create a node by ``(node_type, key)``; merge new meta in.

        The key is lower-cased like the full builder's. An existing label is
        only replaced when it is empty or a bare echo of the key (a placeholder
        — e.g. a trial node labeled by its NCT id gets upgraded to the title),
        so repeat sightings with different raw casings don't churn rows.
        """
        k = (key or "").strip().lower()
        node = db.execute(
            select(KgNode).where(KgNode.node_type == node_type, KgNode.key == k).limit(1)
        ).scalars().first()
        if node is None:
            node = KgNode(
                node_type=node_type, key=k,
                label=(label or key or "").strip()[:512] or k,
                meta=meta or {},
            )
            db.add(node)
            db.flush()
            return str(node.id)
        if meta:
            merged = {**(node.meta or {}), **meta}
            if merged != (node.meta or {}):
                node.meta = merged
        lab = (label or "").strip()[:512]
        cur = (node.label or "").strip()
        if lab and lab != cur and (not cur or cur.lower() == node.key):
            node.label = lab
        db.flush()
        return str(node.id)

    def get_or_create_edge(
        self,
        db: Session,
        src_id: str,
        dst_id: str,
        rel_type: str,
        *,
        t_event: datetime | None = None,
        t_valid: datetime | None = None,
        weight: float = 1.0,
        meta: dict[str, Any] | None = None,
        symmetric: bool = False,
    ) -> tuple[str, bool]:
        """Idempotent edge create: ``(edge_id, created)``.

        An edge "exists" when a live (``t_invalid IS NULL``) row matches
        ``src + dst + rel_type`` — either direction when ``symmetric`` (e.g.
        ``competes_with``). An *invalidated* predecessor does not block a new
        row: the fact gets a fresh validity interval (bi-temporal revival), so
        the dedup key is suffixed with the new ``t_valid`` when the bare key
        is already taken.
        """
        src = uuid.UUID(str(src_id))
        dst = uuid.UUID(str(dst_id))
        if src == dst:
            raise ValueError("Refusing a self-edge.")
        pairs = [(src, dst), (dst, src)] if symmetric else [(src, dst)]
        for s, d in pairs:
            row = db.execute(
                select(KgEdge).where(
                    KgEdge.src_id == s,
                    KgEdge.dst_id == d,
                    KgEdge.rel_type == rel_type,
                    KgEdge.t_invalid.is_(None),
                ).limit(1)
            ).scalars().first()
            if row is not None:
                return str(row.id), False
        valid_from = t_valid if t_valid is not None else t_event
        dedup = f"{rel_type}:{src}->{dst}"
        taken = db.execute(
            select(KgEdge.id).where(KgEdge.dedup_key == dedup).limit(1)
        ).first()
        if taken is not None:
            stamp = (valid_from or datetime.now(timezone.utc)).isoformat()
            dedup = f"{dedup}@{stamp}"[:512]
        edge = KgEdge(
            src_id=src, dst_id=dst, rel_type=rel_type, weight=weight,
            t_event=t_event, t_valid=valid_from, t_invalid=None,
            meta=meta or {}, dedup_key=dedup,
        )
        db.add(edge)
        db.flush()
        return str(edge.id), True

    def live_edges(self, db: Session, rel_type: str) -> list[dict[str, Any]]:
        """All currently-believed (``t_invalid IS NULL``) edges of one type."""
        rows = db.execute(
            select(KgEdge).where(KgEdge.rel_type == rel_type, KgEdge.t_invalid.is_(None))
        ).scalars().all()
        return [_edge_dict(e) for e in rows]

    def invalidate_edges(
        self, db: Session, edge_ids: list[str], when: datetime | None = None
    ) -> int:
        """Bi-temporal retraction: stamp ``t_invalid`` (never delete)."""
        ids = [uuid.UUID(str(i)) for i in edge_ids]
        if not ids:
            return 0
        when = when or datetime.now(timezone.utc)
        rows = db.execute(
            select(KgEdge).where(KgEdge.id.in_(ids), KgEdge.t_invalid.is_(None))
        ).scalars().all()
        for r in rows:
            r.t_invalid = when
        db.flush()
        return len(rows)

    # ── reads ────────────────────────────────────────────────────────────────
    def stats(self, db: Session) -> dict[str, Any]:
        node_rows = db.execute(
            select(KgNode.node_type, func.count()).group_by(KgNode.node_type)
        ).all()
        edge_rows = db.execute(
            select(KgEdge.rel_type, func.count()).group_by(KgEdge.rel_type)
        ).all()
        # A full rebuild clears + reinserts, so the newest node ingest time is the
        # graph's "last built" — surfaced so a stale graph reads as stale.
        last_built = db.execute(select(func.max(KgNode.t_ingested))).scalar()
        return {
            "node_count": sum(r[1] for r in node_rows),
            "edge_count": sum(r[1] for r in edge_rows),
            "nodes_by_type": {r[0]: r[1] for r in node_rows},
            "edges_by_type": {r[0]: r[1] for r in edge_rows},
            "last_built": last_built.isoformat() if last_built else None,
        }

    def search(self, db: Session, q: str, limit: int = 20) -> list[dict[str, Any]]:
        term = (q or "").strip().lower()
        ql = f"%{term}%"
        # Deterministic, sensible ordering. The bare LIKE scan returned rows in
        # arbitrary physical order, which reshuffled on every graph rebuild — so
        # "search resmetirom" could put a trial or catalyst ahead of the asset.
        # Order: exact label match first, then a node-type priority (the entities
        # a user usually means — company/asset/indication/MoA — ahead of
        # trials/catalysts/people), then label.
        type_rank = case(
            (KgNode.node_type == "company", 0),
            (KgNode.node_type == "asset", 1),
            (KgNode.node_type == "indication", 2),
            (KgNode.node_type == "moa_class", 3),
            (KgNode.node_type == "target", 4),
            (KgNode.node_type == "trial", 5),
            (KgNode.node_type == "catalyst", 6),
            (KgNode.node_type == "person", 7),
            else_=9,
        )
        rows = db.execute(
            select(KgNode)
            .where(or_(func.lower(KgNode.label).like(ql), func.lower(KgNode.key).like(ql)))
            .order_by((func.lower(KgNode.label) == term).desc(), type_rank, func.lower(KgNode.label))
            .limit(limit)
        ).scalars().all()
        return [_node_dict(n) for n in rows]

    def _find_center(
        self, db: Session, node_type: str | None, key: str | None, label: str | None
    ) -> KgNode | None:
        conds = []
        if node_type:
            conds.append(KgNode.node_type == node_type)
        if key:
            conds.append(func.lower(KgNode.key) == key.strip().lower())
        elif label:
            conds.append(func.lower(KgNode.label) == label.strip().lower())
        if not conds:
            return None
        node = db.execute(select(KgNode).where(*conds).limit(1)).scalars().first()
        if node is None and label and not key:
            # fall back to a fuzzy label match (e.g. "resmetirom" vs "resmetirom (rezdiffra)")
            like = f"%{label.strip().lower()}%"
            node = db.execute(
                select(KgNode).where(func.lower(KgNode.label).like(like)).limit(1)
            ).scalars().first()
        return node

    @staticmethod
    def _temporal_filter(as_of: datetime | None):
        if as_of is None:
            return None
        return and_(
            or_(KgEdge.t_valid.is_(None), KgEdge.t_valid <= as_of),
            or_(KgEdge.t_invalid.is_(None), KgEdge.t_invalid > as_of),
        )

    def _edges_touching(
        self, db: Session, node_ids: Iterable[uuid.UUID], as_of: datetime | None
    ) -> list[KgEdge]:
        ids = list(node_ids)
        if not ids:
            return []
        conds = [or_(KgEdge.src_id.in_(ids), KgEdge.dst_id.in_(ids))]
        tf = self._temporal_filter(as_of)
        if tf is not None:
            conds.append(tf)
        return list(db.execute(select(KgEdge).where(*conds)).scalars())

    def neighborhood(
        self,
        db: Session,
        node_type: str | None,
        key: str | None,
        label: str | None = None,
        hops: int = 1,
        as_of: datetime | None = None,
        node_cap: int = 120,
    ) -> dict[str, Any]:
        center = self._find_center(db, node_type, key, label)
        if center is None:
            return {"center": None, "nodes": [], "edges": []}

        hops = max(1, min(hops, 2))
        frontier: set[uuid.UUID] = {center.id}
        seen_nodes: set[uuid.UUID] = {center.id}
        edges: dict[uuid.UUID, KgEdge] = {}

        for _ in range(hops):
            hop_edges = self._edges_touching(db, frontier, as_of)
            new_frontier: set[uuid.UUID] = set()
            for e in hop_edges:
                edges[e.id] = e
                for nid in (e.src_id, e.dst_id):
                    if nid not in seen_nodes:
                        if len(seen_nodes) >= node_cap:
                            continue
                        seen_nodes.add(nid)
                        new_frontier.add(nid)
            frontier = new_frontier
            if not frontier:
                break

        # keep only edges whose endpoints are both in the resolved node set
        node_rows = db.execute(select(KgNode).where(KgNode.id.in_(seen_nodes))).scalars().all()
        kept = [e for e in edges.values() if e.src_id in seen_nodes and e.dst_id in seen_nodes]
        return {
            "center": _node_dict(center),
            "nodes": [_node_dict(n) for n in node_rows],
            "edges": [_edge_dict(e) for e in kept],
        }


_STORE: GraphStore = PostgresTableStore()


def get_store() -> GraphStore:
    """Return the active graph store (swap here to change substrate)."""
    return _STORE

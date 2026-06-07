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
from datetime import datetime
from typing import Any, Iterable

from sqlalchemy import and_, delete, func, or_, select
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
        ql = f"%{(q or '').strip().lower()}%"
        rows = db.execute(
            select(KgNode)
            .where(or_(func.lower(KgNode.label).like(ql), func.lower(KgNode.key).like(ql)))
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

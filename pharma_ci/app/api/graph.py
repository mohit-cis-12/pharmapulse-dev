"""Graph-memory API — explore the temporal knowledge graph.

Read endpoints are open to any signed-in user; the rebuild mutates and is
admin-gated (mirrors /landscape).

* ``GET  /graph/stats``    — node/edge counts by type (is the graph populated?).
* ``GET  /graph/search``   — find nodes by label/key (the explorer's entity picker).
* ``GET  /graph/entity``   — a node's 1–2 hop neighborhood, optionally "as of" a date.
* ``POST /graph/rebuild``  — rebuild the graph from current platform data (admin).
"""
from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.database import get_db
from app.dependencies import get_current_user, require_admin, require_section
from app.graph.build import build_graph
from app.graph.store import get_store
from app.trial_graph import build_trial_graph, infer_competes_with

router = APIRouter(prefix="/graph", tags=["graph"], dependencies=[Depends(require_section("intelligence"))])


@router.get("/stats")
def graph_stats(
    db: Session = Depends(get_db),
    _user=Depends(get_current_user),
) -> dict:
    """Node/edge counts by type — tells the UI whether the graph is built yet."""
    return get_store().stats(db)


@router.get("/search")
def graph_search(
    q: str = Query(..., min_length=1, description="Label / key substring"),
    limit: int = Query(default=20, ge=1, le=100),
    db: Session = Depends(get_db),
    _user=Depends(get_current_user),
) -> dict:
    """Find nodes whose label or key matches — feeds the explorer's picker."""
    return {"q": q, "results": get_store().search(db, q, limit)}


@router.get("/entity")
def graph_entity(
    type: str | None = Query(default=None, description="Node type to disambiguate"),
    key: str | None = Query(default=None, description="Canonical key (exact)"),
    label: str | None = Query(default=None, description="Display name (fuzzy fallback)"),
    hops: int = Query(default=1, ge=1, le=2),
    as_of: str | None = Query(default=None, description="ISO date — graph as believed true then"),
    db: Session = Depends(get_db),
    _user=Depends(get_current_user),
) -> dict:
    """A node's neighborhood (nodes + edges) for the force-directed explorer.

    ``as_of`` filters edges to those whose validity interval contains that date
    (the bi-temporal "as-of" query); omit it for the current graph.
    """
    asof_dt: datetime | None = None
    if as_of:
        try:
            asof_dt = datetime.fromisoformat(as_of)
        except ValueError:
            asof_dt = None
    return get_store().neighborhood(
        db, node_type=type, key=key, label=label, hops=hops, as_of=asof_dt
    )


@router.post("/rebuild")
def graph_rebuild(
    db: Session = Depends(get_db),
    _admin=Depends(require_admin),
) -> dict:
    """Rebuild the knowledge graph from current platform data (admin only).

    Runs the full structural rebuild, then the slice-2.2 trial→entity pass
    (canonical sponsor/asset linking + ``competes_with`` inference) over the
    fresh graph. The trial pass is best-effort — resolution tables may not be
    provisioned yet — so a failure there reports instead of failing the rebuild.
    """
    result = build_graph(db)
    try:
        trial_graph = build_trial_graph(db)
        trial_graph["competes_with"] = infer_competes_with(db)
    except Exception as exc:  # noqa: BLE001 — resolution/graph may not be provisioned yet
        db.rollback()
        trial_graph = {"error": str(exc)}
    return {"ok": True, **result, "trial_graph": trial_graph}

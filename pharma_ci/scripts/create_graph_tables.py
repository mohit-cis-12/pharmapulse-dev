"""Create the graph-memory tables (kg_nodes, kg_edges).

Idempotent create_all (mirrors create_intelligence_tables.py) — safe to re-run in
the init chain or by hand.

Run with:  python scripts/create_graph_tables.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import app.models  # noqa: F401,E402  — registers every model on Base.metadata
from app.database import Base, engine  # noqa: E402
from app.models.graph import KgEdge, KgNode  # noqa: E402


def create() -> None:
    Base.metadata.create_all(bind=engine, tables=[KgNode.__table__, KgEdge.__table__])
    print("create_graph_tables: ensured kg_nodes, kg_edges exist.")


if __name__ == "__main__":
    create()

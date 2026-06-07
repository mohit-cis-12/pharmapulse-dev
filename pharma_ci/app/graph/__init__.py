"""Graph-memory package — the temporal knowledge graph + its builder.

* ``store`` — the ``GraphStore`` interface and the default in-Postgres
  (``kg_nodes`` / ``kg_edges``) implementation. The interface is the swap-seam:
  a future Apache AGE / Neo4j backend implements the same methods.
* ``build`` — assembles the graph from the data the platform already has
  (landscape trials, investigators, catalysts, corpus entities).
"""
from app.graph.store import GraphStore, PostgresTableStore, get_store

__all__ = ["GraphStore", "PostgresTableStore", "get_store"]

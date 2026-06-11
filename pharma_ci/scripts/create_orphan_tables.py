"""Create any model-declared table that no earlier init script created.

Safety net for the init chain. Several historical features (admin audit log,
article comments, collections) define SQLAlchemy models but were originally
materialized ad-hoc — there was never a `create_*` script for them, so a fresh
database (e.g. a migrated machine) ends up missing those tables and the
features 500 at runtime.

This imports every module under ``app.models`` so all tables register on
``Base.metadata``, then runs ``create_all(checkfirst=True)`` — which creates
ONLY the missing tables and never alters an existing one (the TimescaleDB
hypertables and everything an earlier script already built are skipped). It is
fully idempotent: a second run creates nothing.

Run with:  python scripts/create_orphan_tables.py
"""
from __future__ import annotations

import importlib
import pkgutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import inspect  # noqa: E402

import app.models  # noqa: E402
from app.database import Base, engine  # noqa: E402


def apply() -> None:
    # Import every model module so its tables register on Base.metadata.
    for mod in pkgutil.iter_modules(app.models.__path__):
        importlib.import_module(f"app.models.{mod.name}")

    existing = set(inspect(engine).get_table_names())
    missing = sorted(t for t in Base.metadata.tables if t not in existing)

    # checkfirst=True → only missing tables are created; existing ones untouched.
    Base.metadata.create_all(bind=engine, checkfirst=True)

    if missing:
        print(f"create_orphan_tables: created {len(missing)} missing table(s): "
              f"{', '.join(missing)}")
    else:
        print("create_orphan_tables: no missing tables (all present).")


if __name__ == "__main__":
    apply()

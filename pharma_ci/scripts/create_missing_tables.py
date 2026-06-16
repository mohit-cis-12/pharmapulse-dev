"""Create any model-declared table that does not exist yet.

Safety net for the per-feature ``create_*_tables.py`` pattern: when a model is
added without its bootstrap script (e.g. ``trial_investigators``,
``therapy_areas``), every endpoint touching it 500s with UndefinedTable on a
fresh database. This imports every module under ``app.models`` so the full
metadata is registered, then runs ``create_all(checkfirst=True)`` — existing
tables are never altered, missing ones are created. Idempotent; safe in the
init chain.

Usage::

    python scripts/create_missing_tables.py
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


def main() -> int:
    for mod in pkgutil.iter_modules(app.models.__path__):
        importlib.import_module(f"app.models.{mod.name}")

    existing = set(inspect(engine).get_table_names())
    declared = set(Base.metadata.tables.keys())
    missing = sorted(declared - existing)
    if not missing:
        print("create_missing_tables: nothing missing.")
        return 0

    Base.metadata.create_all(bind=engine, checkfirst=True)
    now = set(inspect(engine).get_table_names())
    created = sorted(set(missing) & now)
    print(f"create_missing_tables: created {len(created)} table(s): {', '.join(created)}")
    leftover = sorted(declared - now)
    if leftover:
        print(f"create_missing_tables: WARNING still missing: {', '.join(leftover)}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

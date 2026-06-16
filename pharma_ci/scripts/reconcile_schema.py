"""Make an EXISTING database schema-complete vs the ORM models — runs in init.

The init chain (docker-compose.yml) runs `alembic upgrade head` then a long chain
of add_*_column / create_* / setup_auth / backfill / seed scripts. Several of them
load the full ORM model for a table and so assume every column already exists. That
holds on a FRESH db (create_all builds every column up front) but NOT on a db that
predates a feature: the old table is missing the new column, so the first ORM SELECT
over it crashes (e.g. ``column users.tenant_id does not exist``) → init exits 1 →
api/celery never start → production is down.

This step closes that gap up front: for every mapped table that already exists, it
ADD COLUMN IF NOT EXISTS for any column the model declares but the table lacks
(nullable, additive — never drops, alters, retypes, or touches data). Missing
*tables* are left to the dedicated create_* scripts (they carry FK/constraint shape
create_all would not reproduce). Per-column error isolation so one exotic type can't
abort the run. Idempotent: a no-op once the schema is current.

Runs right after `alembic upgrade head` and before setup_auth.py / the add_* chain.
"""
from __future__ import annotations

import importlib
import pkgutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

# Import EVERY model module so all tables register on Base.metadata.
# app.models.__init__ imports most, but not all (e.g. monitors, ontology,
# llm_usage, alert_rules, audit, collab, config_*), so walk the package.
import app.models as models_pkg  # noqa: E402

for _m in pkgutil.iter_modules(models_pkg.__path__):
    try:
        importlib.import_module(f"app.models.{_m.name}")
    except Exception as exc:  # diagnostic only — keep going
        print(f"WARN  could not import app.models.{_m.name}: {exc}")

from sqlalchemy import inspect, text  # noqa: E402
from sqlalchemy.dialects.postgresql import dialect as PGDialect  # noqa: E402

from app.database import Base, engine  # noqa: E402


def reconcile() -> None:
    insp = inspect(engine)
    existing = set(insp.get_table_names())
    dia = PGDialect()

    added: list[tuple[str, str, str]] = []
    failed: list[tuple[str, str, str]] = []
    missing_tables: list[str] = []

    for table in Base.metadata.sorted_tables:
        if table.name not in existing:
            missing_tables.append(table.name)  # left to init's create_* scripts
            continue
        have = {c["name"] for c in insp.get_columns(table.name)}
        for col in table.columns:
            if col.name in have:
                continue
            try:
                ctype = col.type.compile(dialect=dia)
            except Exception as exc:
                failed.append((table.name, col.name, f"type-compile: {exc}"))
                continue
            ddl = f'ALTER TABLE "{table.name}" ADD COLUMN IF NOT EXISTS "{col.name}" {ctype}'
            try:
                with engine.begin() as conn:
                    conn.execute(text(ddl))
                added.append((table.name, col.name, ctype))
            except Exception as exc:
                failed.append((table.name, col.name, str(exc).splitlines()[0]))

    print(f"reconcile_schema: added {len(added)} column(s); "
          f"{len(failed)} failed; {len(missing_tables)} absent table(s) (init creates these).")
    for t, c, ty in added:
        print(f"  + {t}.{c}  {ty}")
    for t, c, e in failed:
        print(f"  ! {t}.{c}  -> {e}")

    # A genuine failure (not just 'absent table') should not be swallowed silently,
    # but it must not block boot either — the dedicated scripts may still fix it.
    if failed:
        print(f"reconcile_schema: WARNING — {len(failed)} column(s) could not be added "
              "(see lines above); continuing so the dedicated scripts can run.")


if __name__ == "__main__":
    reconcile()

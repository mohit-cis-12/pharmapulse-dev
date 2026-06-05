"""Bootstrap the team-login / RBAC schema and seed the first admin.

Idempotent — safe to re-run on every ``docker compose up`` (it runs in the init
chain after ``alembic upgrade head``):

1. Ensure the ``users`` table exists (created by migration 0001 via create_all;
   re-asserted here for safety).
2. Add ``password_hash`` and ``permissions`` columns IF NOT EXISTS, for
   databases created before the RBAC change.
3. Add the ``member`` value to ``user_role_enum`` IF NOT EXISTS.
4. Seed the admin account from ADMIN_EMAIL / ADMIN_PASSWORD if it doesn't exist.
   An existing admin is never modified, so changing the env later won't reset it.

Run with:  python scripts/setup_auth.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import text  # noqa: E402

import app.models  # noqa: F401,E402  — registers every model on Base.metadata
from app.config import settings  # noqa: E402
from app.database import Base, SessionLocal, engine  # noqa: E402
from app.models.user import User, UserRole  # noqa: E402
from app.security import hash_password  # noqa: E402

_COLUMN_STATEMENTS = (
    "ALTER TABLE users ADD COLUMN IF NOT EXISTS password_hash VARCHAR(255)",
    "ALTER TABLE users ADD COLUMN IF NOT EXISTS permissions JSONB NOT NULL "
    "DEFAULT '[]'::jsonb",
)


def _ensure_schema() -> None:
    # The table itself (created by migration 0001's create_all).
    Base.metadata.create_all(bind=engine, tables=[User.__table__])

    # New columns — idempotent via IF NOT EXISTS.
    with engine.begin() as conn:
        for stmt in _COLUMN_STATEMENTS:
            conn.execute(text(stmt))

    # Add the 'member' enum value. ALTER TYPE ... ADD VALUE must run outside a
    # transaction block, so use an AUTOCOMMIT connection.
    with engine.connect() as conn:
        conn = conn.execution_options(isolation_level="AUTOCOMMIT")
        conn.execute(
            text("ALTER TYPE user_role_enum ADD VALUE IF NOT EXISTS 'member'")
        )
    print("setup_auth: ensured users.password_hash, users.permissions, role 'member'.")


def _seed_admin() -> None:
    email = settings.admin_email.strip().lower()
    password = settings.admin_password
    if not email or not password:
        print(
            "setup_auth: ADMIN_EMAIL / ADMIN_PASSWORD not set — skipping admin "
            "seed. Set them in .env and re-run to create the first admin."
        )
        return

    with SessionLocal() as db:
        existing = db.query(User).filter(User.email == email).first()
        if existing is not None:
            print(f"setup_auth: admin {email!r} already exists — left as-is.")
            return
        db.add(
            User(
                email=email,
                name=(settings.admin_name or "Admin").strip(),
                role=UserRole.admin,
                password_hash=hash_password(password),
                permissions=[],
                is_active=True,
            )
        )
        db.commit()
        print(f"setup_auth: seeded admin account {email!r}.")


def main() -> None:
    _ensure_schema()
    _seed_admin()


if __name__ == "__main__":
    main()

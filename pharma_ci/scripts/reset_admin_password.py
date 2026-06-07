"""Reset an admin account's password from the command line.

Recovery path for the chicken-and-egg lockout: ``setup_auth.py`` only *seeds* the
admin and never updates an existing one, so if ``ADMIN_PASSWORD`` in ``.env``
drifts from the stored hash there is otherwise no way back in (the in-app reset
needs a working admin login first).

Usage (inside the api container)::

    docker compose exec api python scripts/reset_admin_password.py
    docker compose exec api python scripts/reset_admin_password.py user@x.com 'NewPass#1'

With no args it uses ADMIN_EMAIL / ADMIN_PASSWORD from the environment. It also
clears the brute-force throttle counter so you can log in immediately.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import redis  # noqa: E402

from app.config import settings  # noqa: E402
from app.database import SessionLocal  # noqa: E402
from app.models.user import User  # noqa: E402
from app.security import hash_password  # noqa: E402


def _clear_throttle(email: str) -> int:
    """Delete any login_fail:{email}:* keys so the reset isn't blocked."""
    try:
        client = redis.Redis.from_url(settings.redis_url, socket_connect_timeout=2)
        keys = list(client.scan_iter(match=f"login_fail:{email}:*"))
        if keys:
            client.delete(*keys)
        client.close()
        return len(keys)
    except Exception as exc:  # noqa: BLE001 - best effort
        print(f"reset_admin_password: could not clear throttle keys: {exc}")
        return 0


def main() -> int:
    email = (sys.argv[1] if len(sys.argv) > 1 else settings.admin_email).strip().lower()
    password = sys.argv[2] if len(sys.argv) > 2 else settings.admin_password

    if not email or not password:
        print(
            "reset_admin_password: need an email and password. Pass them as args "
            "or set ADMIN_EMAIL / ADMIN_PASSWORD.",
            file=sys.stderr,
        )
        return 2

    with SessionLocal() as db:
        user = db.query(User).filter(User.email == email).first()
        if user is None:
            print(f"reset_admin_password: no user {email!r} found.", file=sys.stderr)
            return 1
        user.password_hash = hash_password(password)
        user.is_active = True
        db.commit()

    cleared = _clear_throttle(email)
    print(
        f"reset_admin_password: password reset for {email!r}"
        + (f"; cleared {cleared} throttle key(s)." if cleared else ".")
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

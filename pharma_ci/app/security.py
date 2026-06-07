"""Password hashing (bcrypt) and stateless session tokens (JWT).

Kept dependency-light: bcrypt for hashing, PyJWT for HS256 tokens signed with
``settings.auth_secret_key``. The token's ``sub`` claim is the user's UUID.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import bcrypt
import jwt

from app.config import settings

_ALGORITHM = "HS256"
# bcrypt only hashes the first 72 bytes; longer inputs raise in bcrypt 4.x.
_BCRYPT_MAX_BYTES = 72


def hash_password(password: str) -> str:
    """Return a bcrypt hash for `password`."""
    pw = password.encode("utf-8")[:_BCRYPT_MAX_BYTES]
    return bcrypt.hashpw(pw, bcrypt.gensalt()).decode("utf-8")


def verify_password(password: str, password_hash: str | None) -> bool:
    """Constant-time check of `password` against a stored bcrypt hash."""
    if not password_hash:
        return False
    try:
        pw = password.encode("utf-8")[:_BCRYPT_MAX_BYTES]
        return bcrypt.checkpw(pw, password_hash.encode("utf-8"))
    except (ValueError, TypeError):
        return False


def create_access_token(subject: str) -> str:
    """Issue a signed JWT for `subject` (the user id) valid for the TTL."""
    now = datetime.now(timezone.utc)
    payload = {
        "sub": subject,
        "iat": now,
        "exp": now + timedelta(hours=settings.auth_token_ttl_hours),
    }
    return jwt.encode(payload, settings.auth_secret_key, algorithm=_ALGORITHM)


def decode_access_token(token: str) -> dict:
    """Decode/verify a JWT. Raises jwt.PyJWTError on any problem."""
    return jwt.decode(token, settings.auth_secret_key, algorithms=[_ALGORITHM])


def create_unsubscribe_token(email: str) -> str:
    """Signed, non-expiring token embedding an email for one-click unsubscribe."""
    return jwt.encode(
        {"sub": email, "purpose": "unsub"}, settings.auth_secret_key, algorithm=_ALGORITHM
    )


def read_unsubscribe_token(token: str) -> str | None:
    """Return the email from a valid unsubscribe token, else None."""
    try:
        data = jwt.decode(token, settings.auth_secret_key, algorithms=[_ALGORITHM])
    except jwt.PyJWTError:
        return None
    if data.get("purpose") != "unsub":
        return None
    return data.get("sub")


def create_calendar_token(user_id: str) -> str:
    """Signed, non-expiring token embedding a user id for .ics calendar subscribe.

    Lets a calendar client poll an auth-header-free URL that auto-refreshes
    (Plan.txt A11). The token only grants read access to the (global) catalyst
    calendar — it is not a session token.
    """
    return jwt.encode(
        {"sub": user_id, "purpose": "calendar"}, settings.auth_secret_key, algorithm=_ALGORITHM
    )


def read_calendar_token(token: str) -> str | None:
    """Return the user id from a valid calendar token, else None."""
    try:
        data = jwt.decode(token, settings.auth_secret_key, algorithms=[_ALGORITHM])
    except jwt.PyJWTError:
        return None
    if data.get("purpose") != "calendar":
        return None
    return data.get("sub")

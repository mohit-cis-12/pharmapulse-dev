"""Authentication API — login and current-user lookup.

`POST /auth/login` exchanges email+password for a JWT; `GET /me` returns the
caller's identity and effective permissions (the frontend uses it to drive its
`can()` UI gating).

Brute-force protection: failed logins are counted in Redis per (email, client-IP)
over a 15-minute window; after 5 failures further attempts get HTTP 429. The
counter clears on a successful login. It "fails open" — if Redis is unavailable
the login path is never blocked.
"""
from __future__ import annotations

import redis
from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from app.config import settings
from app.database import get_db
from app.dependencies import get_current_user
from app.entitlements import ALL, visible_indications
from app.models.user import User
from app.schemas.auth import LoginRequest, TokenResponse, UserMe
from app.security import create_access_token, verify_password

router = APIRouter(tags=["auth"])

# --- brute-force throttle on /auth/login -------------------------------------
_MAX_FAILS = 5            # allowed failed attempts ...
_WINDOW_SECONDS = 15 * 60  # ... per 15 minutes, per (email, ip)


def _client_ip(request: Request) -> str:
    """Best-effort real client IP (Cloudflare/proxy aware)."""
    cf = request.headers.get("cf-connecting-ip")
    if cf:
        return cf.strip()
    xff = request.headers.get("x-forwarded-for")
    if xff:
        return xff.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


def _rl_redis():
    try:
        return redis.Redis.from_url(settings.redis_url, socket_connect_timeout=2, socket_timeout=2)
    except Exception:  # noqa: BLE001 - rate limiting must never break login
        return None


def _rl_key(email: str, ip: str) -> str:
    return f"login_fail:{email}:{ip}"


def _too_many_attempts(email: str, ip: str) -> bool:
    client = _rl_redis()
    if client is None:
        return False
    try:
        n = client.get(_rl_key(email, ip))
        return n is not None and int(n) >= _MAX_FAILS
    except Exception:  # noqa: BLE001 - fail open
        return False
    finally:
        try:
            client.close()
        except Exception:  # noqa: BLE001
            pass


def _record_failure(email: str, ip: str) -> None:
    client = _rl_redis()
    if client is None:
        return
    try:
        key = _rl_key(email, ip)
        if client.incr(key) == 1:
            client.expire(key, _WINDOW_SECONDS)
    except Exception:  # noqa: BLE001
        pass
    finally:
        try:
            client.close()
        except Exception:  # noqa: BLE001
            pass


def _clear_failures(email: str, ip: str) -> None:
    client = _rl_redis()
    if client is None:
        return
    try:
        client.delete(_rl_key(email, ip))
    except Exception:  # noqa: BLE001
        pass
    finally:
        try:
            client.close()
        except Exception:  # noqa: BLE001
            pass


@router.post("/auth/login", response_model=TokenResponse)
def login(payload: LoginRequest, request: Request, db: Session = Depends(get_db)) -> TokenResponse:
    """Validate credentials and issue a signed session token."""
    email = payload.email.strip().lower()
    ip = _client_ip(request)

    if _too_many_attempts(email, ip):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many failed login attempts. Please wait a few minutes and try again.",
        )

    user = db.query(User).filter(User.email == email).first()
    if (
        user is None
        or not user.is_active
        or not verify_password(payload.password, user.password_hash)
    ):
        _record_failure(email, ip)
        # One generic message — never reveal whether the email exists.
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect email or password.",
        )

    _clear_failures(email, ip)
    # Shift login stamps so the Morning Brief can show "since last login".
    from datetime import datetime, timezone

    user.previous_login_at = user.last_login_at
    user.last_login_at = datetime.now(timezone.utc)
    db.commit()

    token = create_access_token(str(user.id))
    return TokenResponse(access_token=token)


@router.get("/me", response_model=UserMe)
def me(user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> UserMe:
    """Return the authenticated user's identity, permissions and feed entitlement.

    ``visible_indications`` is resolved here rather than in ``UserMe.from_user`` because
    it needs a session. Called once per app load, so the extra indexed read is free."""
    visible = visible_indications(db, user)
    return UserMe.from_user(
        user, None if visible is ALL else sorted(visible)
    )

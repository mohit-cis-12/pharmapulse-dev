"""FastAPI auth dependencies — resolve the current user and enforce RBAC.

* ``get_current_user``   — decode the Bearer token, load an active user.
* ``require_admin``      — 403 unless the user is an admin.
* ``require_permission`` — factory: 403 unless the user holds a permission key.

Admins implicitly satisfy every ``require_permission`` check (see
``User.has_permission``).
"""
from __future__ import annotations

import uuid
from collections.abc import Callable

import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer
from sqlalchemy.orm import Session

from app.database import get_db
from app.models.user import User, UserRole
from app.security import decode_access_token

# tokenUrl is only used to render the Swagger "Authorize" dialog; tokens are
# issued by /auth/login and sent as `Authorization: Bearer <jwt>`.
oauth2_scheme = OAuth2PasswordBearer(tokenUrl="auth/login", auto_error=True)

_CREDENTIALS_EXC = HTTPException(
    status_code=status.HTTP_401_UNAUTHORIZED,
    detail="Invalid or expired session — please sign in again.",
    headers={"WWW-Authenticate": "Bearer"},
)


def get_current_user(
    token: str = Depends(oauth2_scheme),
    db: Session = Depends(get_db),
) -> User:
    """Resolve the authenticated, active user from the Bearer token."""
    try:
        payload = decode_access_token(token)
        subject = payload.get("sub")
        user_uuid = uuid.UUID(str(subject))
    except (jwt.PyJWTError, ValueError, TypeError):
        raise _CREDENTIALS_EXC

    user = db.get(User, user_uuid)
    if user is None or not user.is_active:
        raise _CREDENTIALS_EXC
    return user


def require_admin(user: User = Depends(get_current_user)) -> User:
    """Allow only admins through."""
    if user.role != UserRole.admin:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="Admin access required."
        )
    return user


def require_permission(permission: str) -> Callable[..., User]:
    """Return a dependency that requires `permission` (admins always pass)."""

    def _dependency(user: User = Depends(get_current_user)) -> User:
        if not user.has_permission(permission):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"You don't have permission to do this ({permission}).",
            )
        return user

    return _dependency

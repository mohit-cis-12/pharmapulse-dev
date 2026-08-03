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
from app.permissions import can_view_section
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


def require_section(*sections: str) -> Callable[..., User]:
    """Return a dependency requiring visibility of AT LEAST ONE of ``sections``.

    Most routers belong to exactly one section. Some genuinely serve two — ``/articles``
    backs both the News reader and the Console's Articles tab; ``/catalysts`` backs the
    Intelligence calendar and the News feed's upcoming-catalysts strip. Gating those to a
    single section 403s the other section's users, so the check is ANY-of.

    The eight (now nine) ``view.*`` keys existed only in the browser: the Admin panel
    wrote them, ``canViewSection`` hid tabs by them, and NOTHING on the server read them.
    A member restricted to News kept a valid 30-day token that still opened every
    Intelligence, Live, Forecast and Workflow endpoint directly — the tabs were hidden,
    the data was not. Applied at the router, so a route added later inherits the gate.

    Back-compat is preserved by ``can_view_section``: a member with no ``view.*`` key at
    all passes everything, which is every account that predates section restrictions.
    """

    if not sections:
        raise ValueError("require_section() needs at least one section")

    def _dependency(user: User = Depends(get_current_user)) -> User:
        if not any(can_view_section(user, s) for s in sections):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=(
                    "Your account doesn't have access to the "
                    f"{' or '.join(sections)} section."
                ),
            )
        return user

    return _dependency

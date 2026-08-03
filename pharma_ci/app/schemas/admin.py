"""Schemas for the admin user-management endpoints."""
from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel

from app.models.user import User, UserRole


class PermissionInfo(BaseModel):
    key: str
    label: str
    # "permission" = an edit/config capability; "section" = a top-nav visibility
    # toggle (view.*). The Admin panel renders the two groups separately.
    kind: str = "permission"


class AdminUser(BaseModel):
    id: str
    email: str
    name: str | None
    role: str
    is_admin: bool
    permissions: list[str]
    is_active: bool
    created_at: datetime | None
    # Feed grants. EMPTY means unrestricted (sees every feed) -- the same "no key at all
    # means full access" convention the view.* section keys use. Always [] for an admin.
    indications: list[str] = []

    @classmethod
    def from_user(cls, user: User, indications: list[str] | None = None) -> "AdminUser":
        role = user.role.value if isinstance(user.role, UserRole) else str(user.role)
        return cls(
            id=str(user.id),
            email=user.email,
            name=user.name,
            role=role,
            is_admin=user.role == UserRole.admin,
            permissions=list(user.permissions or []),
            is_active=user.is_active,
            created_at=user.created_at,
            indications=sorted(indications or []),
        )


class UserIndications(BaseModel):
    """A user's feed access, as the admin panel renders it."""

    # True when the user sees every feed -- either an admin, or a member with no grants.
    unrestricted: bool
    # The granted keys ([] when unrestricted).
    indications: list[str]
    # Every enabled feed key, so the picker tracks the live registry with no hardcoding.
    available: list[str]


class SetUserIndicationsRequest(BaseModel):
    # [] clears every grant and returns the user to unrestricted.
    indications: list[str]


class CreateUserRequest(BaseModel):
    email: str
    password: str
    name: str | None = None
    role: str = "member"  # "admin" | "member"
    permissions: list[str] = []


class UpdateUserRequest(BaseModel):
    # All optional — only provided fields are changed.
    name: str | None = None
    role: str | None = None
    permissions: list[str] | None = None
    is_active: bool | None = None
    password: str | None = None

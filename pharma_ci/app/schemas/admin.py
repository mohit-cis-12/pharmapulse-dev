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

    @classmethod
    def from_user(cls, user: User) -> "AdminUser":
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
        )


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

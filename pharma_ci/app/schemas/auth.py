"""Schemas for the login / current-user endpoints."""
from __future__ import annotations

from pydantic import BaseModel

from app.models.user import User, UserRole


class LoginRequest(BaseModel):
    # Plain str (not EmailStr) to avoid pulling in email-validator.
    email: str
    password: str


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"


class UserMe(BaseModel):
    """The authenticated user's identity + effective permissions."""

    id: str
    email: str
    name: str | None
    role: str
    is_admin: bool
    permissions: list[str]

    @classmethod
    def from_user(cls, user: User) -> "UserMe":
        return cls(
            id=str(user.id),
            email=user.email,
            name=user.name,
            role=user.role.value if isinstance(user.role, UserRole) else str(user.role),
            is_admin=user.role == UserRole.admin,
            permissions=list(user.permissions or []),
        )

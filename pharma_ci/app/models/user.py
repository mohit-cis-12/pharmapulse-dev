"""User-facing config models — users, watchlists, keywords, entity aliases."""
from __future__ import annotations

import enum
import uuid

from sqlalchemy import (
    Boolean,
    Column,
    DateTime,
    ForeignKey,
    Integer,
    String,
    UniqueConstraint,
    text,
)
from sqlalchemy import Enum as SQLEnum
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.sql import func

from app.database import Base


class UserRole(str, enum.Enum):
    # admin = full access (every permission implicitly). member = team user whose
    # access is governed by the per-account `permissions` list. reviewer/reader
    # are retained for backwards-compat with the original schema.
    admin = "admin"
    member = "member"
    reviewer = "reviewer"
    reader = "reader"


class AliasEntityType(str, enum.Enum):
    company = "company"
    product = "product"
    molecule = "molecule"


class User(Base):
    """An application user (admin, reviewer or reader)."""

    __tablename__ = "users"

    id = Column(PGUUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    email = Column(String(512), nullable=False, unique=True)
    name = Column(String(512), nullable=True)
    role = Column(
        SQLEnum(UserRole, name="user_role_enum"),
        nullable=False,
        default=UserRole.member,
    )
    # bcrypt hash of the user's password. Nullable so a user can exist before a
    # password is set (e.g. created by the admin, awaiting first login setup).
    password_hash = Column(String(255), nullable=True)
    # Per-account grants for members — a JSON array of permission keys from
    # app.permissions.ALL_PERMISSIONS. Ignored for admins (who have all rights).
    permissions = Column(
        JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb")
    )
    is_active = Column(Boolean, nullable=False, default=True)
    # Multi-tenancy seam (Phase-0 column; P1 §A). NULL = platform-internal — the user
    # sees every indication (today's single-team behavior). A non-NULL tenant_id scopes
    # the user's reads to the tenant's indication grant (app.entitlements).
    tenant_id = Column(PGUUID(as_uuid=True), nullable=True)
    created_at = Column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    # Login tracking for the Morning Brief ("what changed since last login").
    # On each login we shift last_login_at → previous_login_at, so the brief can
    # show everything new since the prior session.
    last_login_at = Column(DateTime(timezone=True), nullable=True)
    previous_login_at = Column(DateTime(timezone=True), nullable=True)

    def has_permission(self, permission: str) -> bool:
        """True if this user may perform `permission` (admins always may)."""
        if self.role == UserRole.admin:
            return True
        perms = self.permissions or []
        return permission in perms

    def __repr__(self) -> str:
        return f"<User id={self.id} email={self.email!r} role={self.role}>"


class Watchlist(Base):
    """A user's saved interest profile used to personalise alerts."""

    __tablename__ = "watchlists"

    id = Column(PGUUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id = Column(
        PGUUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    name = Column(String(255), nullable=True)
    companies = Column(ARRAY(String), nullable=True)
    products = Column(ARRAY(String), nullable=True)
    therapy_areas = Column(ARRAY(String), nullable=True)
    geographies = Column(ARRAY(String), nullable=True)
    event_types = Column(ARRAY(String), nullable=True)
    created_at = Column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    def __repr__(self) -> str:
        return f"<Watchlist id={self.id} name={self.name!r} user={self.user_id}>"


class Keyword(Base):
    """A weighted keyword used by the Stage A keyword filter."""

    __tablename__ = "keywords"

    id = Column(PGUUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    group_name = Column(String(100), nullable=True, index=True)
    keyword = Column(String(512), nullable=True)
    weight = Column(Integer, nullable=False, default=1)
    is_active = Column(Boolean, nullable=False, default=True)
    created_at = Column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    def __repr__(self) -> str:
        return f"<Keyword id={self.id} keyword={self.keyword!r} group={self.group_name!r}>"


class EntityAlias(Base):
    """Maps an alias to a canonical entity name for normalisation."""

    __tablename__ = "entity_aliases"
    __table_args__ = (
        UniqueConstraint("alias", "entity_type", name="uq_entity_alias_alias_type"),
    )

    id = Column(PGUUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    canonical_name = Column(String(512), nullable=True)
    alias = Column(String(512), nullable=True)
    entity_type = Column(
        SQLEnum(AliasEntityType, name="alias_entity_type_enum"), nullable=True
    )
    created_at = Column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    def __repr__(self) -> str:
        return (
            f"<EntityAlias canonical={self.canonical_name!r} alias={self.alias!r}>"
        )


class EntityFollow(Base):
    """A user 'following' a canonical entity (company / product / molecule / …).

    Powers the personalized "My Watchlist" feed: one row per (user, entity).
    entity_value matches ``ArticleEntity.normalized_value``.
    """

    __tablename__ = "entity_follows"
    __table_args__ = (
        UniqueConstraint(
            "user_id", "entity_type", "entity_value", name="uq_entity_follow"
        ),
    )

    id = Column(PGUUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id = Column(
        PGUUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    entity_type = Column(String(32), nullable=False)
    entity_value = Column(String(512), nullable=False)
    created_at = Column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    def __repr__(self) -> str:
        return (
            f"<EntityFollow user={self.user_id} {self.entity_type}={self.entity_value!r}>"
        )


class SavedSearch(Base):
    """A user's saved search (e.g. a Competitors query) to re-run later."""

    __tablename__ = "saved_searches"

    id = Column(PGUUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id = Column(
        PGUUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    name = Column(String(255), nullable=False)
    kind = Column(String(32), nullable=False, default="entity")
    query = Column(String(512), nullable=True)
    created_at = Column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    def __repr__(self) -> str:
        return f"<SavedSearch user={self.user_id} name={self.name!r}>"

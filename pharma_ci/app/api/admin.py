"""Admin user-management API — admin-only account & permission control.

Every route requires an admin (``require_admin``). The admin creates accounts,
assigns the ``admin``/``member`` role, and toggles per-account permission keys
that gate the configuration surfaces (see ``app.permissions``).
"""
from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app import audit
from app.database import get_db
from app.dependencies import require_admin
from app.entitlements import ACCESS_ROLES, user_granted_indications
from app.indications import get_enabled_keys
from app.models.email_suppression import EmailSuppression
from app.models.user import User, UserRole
from app.models.user_indication_assignment import UserIndicationAssignment
from app.permissions import PERMISSION_LABELS, SECTION_LABELS, sanitize
from app.schemas.admin import (
    AdminUser,
    CreateUserRequest,
    PermissionInfo,
    SetUserIndicationsRequest,
    UpdateUserRequest,
    UserIndications,
)
from app.security import hash_password

router = APIRouter(prefix="/admin", tags=["admin"], dependencies=[Depends(require_admin)])

_MIN_PASSWORD_LEN = 8

# The role written for a read-access grant. The table also carries `owner` and `analyst`
# (both entitle reads today); v1 grants read access only, so every row we write is a
# viewer. Widening to per-feed capabilities means writing the other two here.
_GRANT_ROLE = "viewer"


def _clear_grants(db: Session, user_id: uuid.UUID) -> None:
    """Drop a user's ACCESS grants, leaving alert-delivery rows untouched.

    ``user_indication_assignment`` is shared with recipient delivery (role='recipient',
    channel='to'|'bcc'). Filtering on the access roles is what keeps a feed-access edit
    from silently unsubscribing someone from their alert emails."""
    db.query(UserIndicationAssignment).filter(
        UserIndicationAssignment.user_id == user_id,
        UserIndicationAssignment.role.in_(ACCESS_ROLES),
    ).delete(synchronize_session=False)


def _parse_role(value: str) -> UserRole:
    """Accept only the two UI roles; reject anything else."""
    v = (value or "").strip().lower()
    if v == "admin":
        return UserRole.admin
    if v == "member":
        return UserRole.member
    raise HTTPException(
        status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
        detail="role must be 'admin' or 'member'.",
    )


def _get_user_or_404(db: Session, user_id: str) -> User:
    try:
        uid = uuid.UUID(user_id)
    except ValueError:
        raise HTTPException(status_code=404, detail="User not found.")
    user = db.get(User, uid)
    if user is None:
        raise HTTPException(status_code=404, detail="User not found.")
    return user


def _admin_count(db: Session, exclude_id: uuid.UUID | None = None) -> int:
    """Number of active admins, optionally excluding one user."""
    q = db.query(User).filter(User.role == UserRole.admin, User.is_active.is_(True))
    if exclude_id is not None:
        q = q.filter(User.id != exclude_id)
    return q.count()


@router.get("/permissions", response_model=list[PermissionInfo])
def list_permissions() -> list[PermissionInfo]:
    """The full catalogue for the admin panel: edit permissions + section toggles."""
    perms = [
        PermissionInfo(key=k, label=v, kind="permission")
        for k, v in PERMISSION_LABELS.items()
    ]
    sections = [
        PermissionInfo(key=k, label=v, kind="section")
        for k, v in SECTION_LABELS.items()
    ]
    return perms + sections


@router.get("/feeds", response_model=list[str])
def list_feeds(db: Session = Depends(get_db)) -> list[str]:
    """Every enabled feed key — the options in the Team tab's feed-access picker.

    Straight from the live registry, so onboarding a new indication makes it grantable
    with no frontend change."""
    return sorted(get_enabled_keys(db))


@router.get("/users", response_model=list[AdminUser])
def list_users(db: Session = Depends(get_db)) -> list[AdminUser]:
    users = db.query(User).order_by(User.created_at.asc()).all()
    # One grouped read for every user's grants rather than a lookup per row.
    grants: dict[uuid.UUID, list[str]] = {}
    for uid, ind in db.query(
        UserIndicationAssignment.user_id, UserIndicationAssignment.indication
    ).filter(UserIndicationAssignment.role.in_(ACCESS_ROLES)).all():
        grants.setdefault(uid, []).append(ind)
    return [AdminUser.from_user(u, grants.get(u.id, [])) for u in users]


@router.get("/users/{user_id}/indications", response_model=UserIndications)
def get_user_indications(user_id: str, db: Session = Depends(get_db)) -> UserIndications:
    """Which feeds this account may read. Empty grants = every feed (see `visible_indications`)."""
    user = _get_user_or_404(db, user_id)
    available = sorted(get_enabled_keys(db))
    if user.role == UserRole.admin:
        return UserIndications(unrestricted=True, indications=[], available=available)
    granted = sorted(user_granted_indications(db, user))
    return UserIndications(
        unrestricted=not granted, indications=granted, available=available
    )


@router.put("/users/{user_id}/indications", response_model=UserIndications)
def set_user_indications(
    user_id: str,
    payload: SetUserIndicationsRequest,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
) -> UserIndications:
    """Replace a member's feed grants. An EMPTY list restores unrestricted access.

    Refuses on an admin target: admins are ``ALL`` unconditionally, so storing grants that
    ``visible_indications`` will never consult would render a lie in the admin panel."""
    user = _get_user_or_404(db, user_id)
    if user.role == UserRole.admin:
        raise HTTPException(status_code=409, detail="Admins always see every feed.")

    available = set(get_enabled_keys(db))
    requested = {k.strip().upper() for k in payload.indications if k and k.strip()}
    unknown = sorted(requested - available)
    if unknown:
        # Validate before writing: `indication` is a live FK to therapy_areas.key, so an
        # unknown key would fail at the DB with an opaque IntegrityError.
        raise HTTPException(
            status_code=422, detail=f"Unknown feed(s): {', '.join(unknown)}"
        )

    _clear_grants(db, user.id)
    for key in sorted(requested):
        db.add(UserIndicationAssignment(user_id=user.id, indication=key, role=_GRANT_ROLE))
    db.commit()

    audit.record(
        db, admin, "user.indications.set", target=user.email,
        detail=(", ".join(sorted(requested)) or "(unrestricted)"),
    )
    return UserIndications(
        unrestricted=not requested,
        indications=sorted(requested),
        available=sorted(available),
    )


@router.post("/users", response_model=AdminUser, status_code=status.HTTP_201_CREATED)
def create_user(
    payload: CreateUserRequest,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
) -> AdminUser:
    email = payload.email.strip().lower()
    if not email:
        raise HTTPException(status_code=422, detail="Email is required.")
    if len(payload.password) < _MIN_PASSWORD_LEN:
        raise HTTPException(
            status_code=422,
            detail=f"Password must be at least {_MIN_PASSWORD_LEN} characters.",
        )
    if db.query(User).filter(User.email == email).first() is not None:
        raise HTTPException(status_code=409, detail="A user with that email already exists.")

    role = _parse_role(payload.role)
    user = User(
        email=email,
        name=(payload.name or "").strip() or None,
        role=role,
        password_hash=hash_password(payload.password),
        permissions=[] if role == UserRole.admin else sanitize(payload.permissions),
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    audit.record(db, admin, "user.create", target=user.email, detail=f"role={role.value}")
    # A brand-new account holds no grants, so it starts unrestricted -- grants are set
    # afterwards via PUT /admin/users/{id}/indications.
    return AdminUser.from_user(user)


@router.patch("/users/{user_id}", response_model=AdminUser)
def update_user(
    user_id: str,
    payload: UpdateUserRequest,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
) -> AdminUser:
    user = _get_user_or_404(db, user_id)

    if payload.name is not None:
        user.name = payload.name.strip() or None

    if payload.role is not None:
        new_role = _parse_role(payload.role)
        # Guard: don't demote the last remaining admin.
        if (
            user.role == UserRole.admin
            and new_role != UserRole.admin
            and _admin_count(db, exclude_id=user.id) == 0
        ):
            raise HTTPException(status_code=409, detail="Can't demote the last admin.")
        user.role = new_role
        if new_role == UserRole.admin:
            user.permissions = []  # admins hold every permission implicitly
            # ...and see every feed, so leave no stale grants behind to reappear if they
            # are ever demoted back to member.
            _clear_grants(db, user.id)

    if payload.permissions is not None and user.role != UserRole.admin:
        user.permissions = sanitize(payload.permissions)

    if payload.is_active is not None:
        # Guard: don't deactivate yourself or the last admin.
        if payload.is_active is False:
            if user.id == admin.id:
                raise HTTPException(status_code=409, detail="You can't deactivate yourself.")
            if user.role == UserRole.admin and _admin_count(db, exclude_id=user.id) == 0:
                raise HTTPException(status_code=409, detail="Can't deactivate the last admin.")
        user.is_active = payload.is_active

    if payload.password is not None:
        if len(payload.password) < _MIN_PASSWORD_LEN:
            raise HTTPException(
                status_code=422,
                detail=f"Password must be at least {_MIN_PASSWORD_LEN} characters.",
            )
        user.password_hash = hash_password(payload.password)

    db.commit()
    db.refresh(user)
    audit.record(db, admin, "user.update", target=user.email)
    return AdminUser.from_user(user, sorted(user_granted_indications(db, user)))


class SuppressionItem(BaseModel):
    email: str
    reason: str | None = None


@router.get("/suppressions", response_model=list[SuppressionItem])
def list_suppressions(db: Session = Depends(get_db)) -> list[SuppressionItem]:
    rows = db.query(EmailSuppression).order_by(EmailSuppression.created_at.desc()).all()
    return [SuppressionItem(email=r.email, reason=r.reason) for r in rows]


@router.post("/suppressions", response_model=SuppressionItem, status_code=status.HTTP_201_CREATED)
def add_suppression(payload: SuppressionItem, db: Session = Depends(get_db)) -> SuppressionItem:
    email = payload.email.strip().lower()
    if not email:
        raise HTTPException(status_code=422, detail="email is required.")
    reason = (payload.reason or "manual").strip()
    if db.query(EmailSuppression).filter(EmailSuppression.email == email).first() is None:
        db.add(EmailSuppression(email=email, reason=reason))
        db.commit()
    return SuppressionItem(email=email, reason=reason)


@router.delete("/suppressions")
def remove_suppression(email: str = Query(...), db: Session = Depends(get_db)) -> dict:
    db.query(EmailSuppression).filter(
        EmailSuppression.email == email.strip().lower()
    ).delete()
    db.commit()
    return {"ok": True}


@router.delete("/users/{user_id}")
def delete_user(
    user_id: str,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
) -> dict:
    user = _get_user_or_404(db, user_id)
    if user.id == admin.id:
        raise HTTPException(status_code=409, detail="You can't delete yourself.")
    if user.role == UserRole.admin and _admin_count(db, exclude_id=user.id) == 0:
        raise HTTPException(status_code=409, detail="Can't delete the last admin.")
    email = user.email
    # Delete the grants EXPLICITLY. The DDL in
    # scripts/create_user_indication_assignment_table.py declares
    # `user_id ... REFERENCES users(id) ON DELETE CASCADE`, but the live table has no
    # foreign key at all -- it predates that clause and CREATE TABLE IF NOT EXISTS never
    # re-applied it (verified on staging: pg_constraint shows only the primary key).
    # Relying on the cascade left orphaned grant rows behind every deleted account.
    db.query(UserIndicationAssignment).filter(
        UserIndicationAssignment.user_id == user.id
    ).delete(synchronize_session=False)
    db.delete(user)
    db.commit()
    audit.record(db, admin, "user.delete", target=email)
    return {"ok": True}

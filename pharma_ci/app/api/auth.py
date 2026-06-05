"""Authentication API — login and current-user lookup.

`POST /auth/login` exchanges email+password for a JWT; `GET /me` returns the
caller's identity and effective permissions (the frontend uses it to drive its
`can()` UI gating).
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.database import get_db
from app.dependencies import get_current_user
from app.models.user import User
from app.schemas.auth import LoginRequest, TokenResponse, UserMe
from app.security import create_access_token, verify_password

router = APIRouter(tags=["auth"])


@router.post("/auth/login", response_model=TokenResponse)
def login(payload: LoginRequest, db: Session = Depends(get_db)) -> TokenResponse:
    """Validate credentials and issue a signed session token."""
    email = payload.email.strip().lower()
    user = db.query(User).filter(User.email == email).first()
    if (
        user is None
        or not user.is_active
        or not verify_password(payload.password, user.password_hash)
    ):
        # One generic message — never reveal whether the email exists.
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect email or password.",
        )
    # Shift login stamps so the Morning Brief can show "since last login".
    from datetime import datetime, timezone

    user.previous_login_at = user.last_login_at
    user.last_login_at = datetime.now(timezone.utc)
    db.commit()

    token = create_access_token(str(user.id))
    return TokenResponse(access_token=token)


@router.get("/me", response_model=UserMe)
def me(user: User = Depends(get_current_user)) -> UserMe:
    """Return the authenticated user's identity + effective permissions."""
    return UserMe.from_user(user)

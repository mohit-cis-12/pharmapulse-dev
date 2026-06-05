"""Public unsubscribe endpoint — one-click (RFC 8058) + browser link.

The signed token embeds the recipient's email (see app.security). No auth: the
token is the credential. Adds the email to the suppression list so it's never
emailed again.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from fastapi.responses import HTMLResponse
from sqlalchemy.orm import Session

from app.database import get_db
from app.models.email_suppression import EmailSuppression
from app.security import read_unsubscribe_token

router = APIRouter(tags=["unsubscribe"])


def _suppress(db: Session, email: str) -> None:
    email = email.strip().lower()
    if db.query(EmailSuppression).filter(EmailSuppression.email == email).first() is None:
        db.add(EmailSuppression(email=email, reason="unsubscribe"))
        db.commit()


@router.get("/unsubscribe", response_class=HTMLResponse, include_in_schema=False)
def unsubscribe_get(token: str = Query(...), db: Session = Depends(get_db)) -> HTMLResponse:
    email = read_unsubscribe_token(token)
    if not email:
        return HTMLResponse("<h3>Invalid or expired unsubscribe link.</h3>", status_code=400)
    _suppress(db, email)
    return HTMLResponse(
        f"<h3>Unsubscribed</h3><p>{email} will no longer receive CI Scientists emails.</p>"
    )


@router.post("/unsubscribe")
def unsubscribe_post(token: str = Query(...), db: Session = Depends(get_db)) -> dict:
    """RFC 8058 one-click target (mail clients POST here)."""
    email = read_unsubscribe_token(token)
    if not email:
        return {"ok": False}
    _suppress(db, email)
    return {"ok": True}

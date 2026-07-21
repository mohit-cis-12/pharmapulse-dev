"""Global trusted-source allowlist API.

Lets the in-app "Trusted sources" screen read and edit the platform-wide
allowlist of trusted publishers. Changes take effect on the next ingestion
cycle (``app.filtering.load_allowlist`` reads the row per run).
"""
from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.database import get_db
from app.dependencies import get_current_user, require_permission
from app.filtering import load_allowlist
from app.models.source_allowlist import SourceAllowlist
from app.schemas.source_allowlist import (
    SourceAllowlistRead,
    SourceAllowlistUpdate,
)

# Router-level auth: the GET routes here had none, and with no global auth
# middleware in app.main that made them anonymously readable over the public
# tunnel. Write routes keep their stricter require_* dependency on top.
router = APIRouter(
    prefix="/source-allowlist",
    tags=["allowlist"],
    dependencies=[Depends(get_current_user)],
)


def _clean_list(values: list[str]) -> list[str]:
    """Trim, drop blanks, de-duplicate (case-insensitive) — preserve order."""
    seen: set[str] = set()
    out: list[str] = []
    for v in values or []:
        s = str(v or "").strip()
        if not s or s.lower() in seen:
            continue
        seen.add(s.lower())
        out.append(s)
    return out


@router.get("", response_model=SourceAllowlistRead)
def get_allowlist(db: Session = Depends(get_db)) -> SourceAllowlistRead:
    """Return the global trusted-source allowlist (seeded defaults if no row)."""
    return SourceAllowlistRead(**load_allowlist(db))


@router.put(
    "",
    response_model=SourceAllowlistRead,
    dependencies=[Depends(require_permission("config.allowlist"))],
)
def update_allowlist(
    payload: SourceAllowlistUpdate, db: Session = Depends(get_db)
) -> SourceAllowlistRead:
    """Upsert the single global allowlist row (id is always 1)."""
    row = db.get(SourceAllowlist, 1)
    if row is None:
        row = SourceAllowlist(id=1)
        db.add(row)

    row.enabled = payload.enabled
    row.patterns = _clean_list(payload.patterns)

    db.commit()
    return SourceAllowlistRead(**load_allowlist(db))

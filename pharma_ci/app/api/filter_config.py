"""Per-feed news Filter API.

Lets the in-app Filter page read and edit each feed's filter knobs —
include / exclude keywords, blocked publishers, recency window, and the
AI relevance gate toggle. Changes take effect on the next ingestion cycle
(``app.filtering.load_filter_config`` reads the row per run).
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.database import get_db
from app.dependencies import get_current_user, require_permission, require_section
from app.entitlements import require_entitled_feed_path
from app.filtering import load_filter_config
from app.indications import is_valid_feed
from app.models.feed_filter import FeedFilterConfig
from app.schemas.filter_config import FilterConfigRead, FilterConfigUpdate

# Router-level auth: the write routes here are permission-gated, but the GET
# reads were left open — same forgotten-auth gap as /sources. With the backend on
# a public tunnel and no global auth middleware, that exposed feed config, keyword
# rules, filters, trial-change data and recipient emails to anyone. Every one of
# these is called by the authed frontend (request() sends the bearer), and the
# sibling /trials/{nct} page already requires auth, so gating the whole router is
# correct and non-breaking.
# Router-level feed entitlement -- see feed_config.py for the rationale.
router = APIRouter(
    prefix="/feeds",
    tags=["filter"],
    dependencies=[Depends(require_section("news")), Depends(get_current_user), Depends(require_entitled_feed_path("feed_key"))],
)

def _feed(db: Session, feed_key: str) -> str:
    """Validate a feed key against the live registry (P1-C2)."""
    key = feed_key.upper()
    if not is_valid_feed(db, key):
        raise HTTPException(status_code=404, detail=f"Unknown feed: {feed_key}")
    return key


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


@router.get("/{feed_key}/filter", response_model=FilterConfigRead)
def get_filter(feed_key: str, db: Session = Depends(get_db)) -> FilterConfigRead:
    """Return a feed's filter configuration (seeded defaults if no row)."""
    key = _feed(db, feed_key)
    cfg = load_filter_config(db, key)
    return FilterConfigRead(feed_key=key, **cfg)


@router.put(
    "/{feed_key}/filter",
    response_model=FilterConfigRead,
    dependencies=[Depends(require_permission("config.filters"))],
)
def update_filter(
    feed_key: str,
    payload: FilterConfigUpdate,
    db: Session = Depends(get_db),
) -> FilterConfigRead:
    """Upsert a feed's filter configuration."""
    key = _feed(db, feed_key)
    row = db.get(FeedFilterConfig, key)
    if row is None:
        row = FeedFilterConfig(feed_key=key)
        db.add(row)

    row.include_keywords = _clean_list(payload.include_keywords)
    row.exclude_keywords = _clean_list(payload.exclude_keywords)
    row.blocked_publishers = _clean_list(payload.blocked_publishers)
    row.recency_hours = payload.recency_hours
    row.ai_relevance_enabled = payload.ai_relevance_enabled

    db.commit()
    return FilterConfigRead(feed_key=key, **load_filter_config(db, key))

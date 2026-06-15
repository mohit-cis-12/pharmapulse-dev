"""Indication-scoped entitlements — the single read-path filter (P1 §A / mechanism #1).

ONE accessor (``visible_indications``) + ONE filter family (``scope_*``), applied at the
query layer, never per-endpoint. The ``ALL`` sentinel means "no scoping", so admins and
platform-internal users (``tenant_id is None`` — the only users today) are unaffected;
scoping switches on only for users that belong to a tenant. A tenant user's reads are
filtered to the tenant's indication grant, optionally narrowed by the user's own
``user_indication_assignment`` rows (a junior analyst sees a subset of the tenant's set).

The tenant substrate tables (``tenant_indication_grant``, ``user_indication_assignment``)
are Phase-0 raw-SQL tables with no ORM model, so they are queried via ``text()`` here.
The ``scope_*`` clause helpers compose into the query builders and the scope-gateway
(``app/scope_gateway.py``); a future scoped table registers its rule there.
"""
from __future__ import annotations

from fastapi import Depends, HTTPException
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.database import get_db
from app.dependencies import get_current_user
from app.models.enrichment import ArticleAIAnalysis
from app.models.intelligence import LandscapeTrial
from app.models.user import UserRole


class _All:
    """Sentinel meaning 'no scoping' (admin / platform-internal)."""

    __slots__ = ()

    def __repr__(self) -> str:  # pragma: no cover
        return "ALL"


ALL = _All()


def visible_indications(db: Session, user) -> "set[str] | _All":
    """The set of indication keys ``user`` may read, or ``ALL`` (no filter).

    - admin, or platform-internal (``tenant_id`` is None) -> ``ALL`` (today's behavior).
    - tenant user -> the tenant's grant, narrowed by the user's own assignments
      (effective = tenant_grant ∩ (user_assignments or tenant_grant)).
    - tenant with no grant -> empty set (fail-closed: sees nothing)."""
    if getattr(user, "role", None) == UserRole.admin or getattr(user, "tenant_id", None) is None:
        return ALL
    tenant_keys = set(db.execute(
        text("SELECT indication FROM tenant_indication_grant WHERE tenant_id = :t"),
        {"t": str(user.tenant_id)},
    ).scalars().all())
    if not tenant_keys:
        return set()
    user_keys = set(db.execute(
        text("SELECT indication FROM user_indication_assignment "
             "WHERE user_id = :u AND role IN ('owner', 'analyst', 'viewer')"),
        {"u": str(user.id)},
    ).scalars().all())
    return (tenant_keys & user_keys) if user_keys else tenant_keys


def get_visible_indications(db: Session = Depends(get_db), user=Depends(get_current_user)):
    """FastAPI dependency — resolve the entitlement token once per request."""
    return visible_indications(db, user)


# ── the scope_* filter family (composes into the shared query builders) ──
def scope_articles(stmt, visible):
    """Scope an articles/enrichment query: visible iff ANY content indication is entitled
    (Postgres array-overlap on the GIN-indexed content_indications)."""
    if visible is ALL:
        return stmt
    return stmt.where(ArticleAIAnalysis.content_indications.op("&&")(list(visible)))


def scope_trials(stmt, visible):
    # P2 "retire the 1:1": scope on the AUTHORITATIVE trial_indications membership plane, not
    # the LandscapeTrial.indication scalar (a tenant-isolation read must read the authority,
    # not a soon-to-be-cache — r9-X4). Behavior-preserving today (trial_indications seeded 1:1,
    # gate-proven; old/new both = 199 trials for {MASH}).
    if visible is ALL:
        return stmt
    from app import membership
    return stmt.where(LandscapeTrial.nct_id.in_(membership.trial_nct_subquery_for(visible)))


def scope_feed_key(stmt, model, visible):
    if visible is ALL:
        return stmt
    return stmt.where(model.feed_key.in_(list(visible)))


def require_article_visible(db, article_id, visible) -> None:
    """404 a caller acting on an article outside its entitlement (mechanism #1).

    The single-row analogue of ``scope_articles``: an article is visible iff its AI
    analysis's ``content_indications`` overlaps ``visible``. Used by the by-id article
    endpoints (detail, audit, fetch, mark) where there is no list query to filter.
    No-op for platform-internal/admin (``visible is ALL``). An un-enriched article
    (no analysis row) is not visible to a tenant — fail-closed. Raises 404 (never 403)
    so the endpoint is not an article-id existence oracle."""
    if visible is ALL:
        return
    ok = db.execute(
        select(ArticleAIAnalysis.article_id).where(
            ArticleAIAnalysis.article_id == article_id,
            ArticleAIAnalysis.content_indications.op("&&")(list(visible)),
        )
    ).first()
    if ok is None:
        raise HTTPException(status_code=404, detail="Article not found")


def require_indication_visible(visible, key) -> None:
    """404 a caller requesting an indication outside its entitlement (mechanism #1).

    For endpoints keyed by a single indication (a feed, a trial-report export, an
    indication landscape view): the indication is visible iff ``key`` is in
    ``visible``. No-op for platform-internal/admin (``visible is ALL``). 404 (never
    403) so it is not an indication-existence oracle."""
    if visible is ALL:
        return
    if key not in visible:
        raise HTTPException(status_code=404, detail="Unknown indication")

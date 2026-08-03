"""Indication-scoped entitlements — the single read-path filter (P1 §A / mechanism #1).

ONE accessor (``visible_indications``) + ONE filter family (``scope_*``), applied at the
query layer, never per-endpoint. The ``ALL`` sentinel means "no scoping".

Two independent ways a user can be scoped:

* **Per-user feed grants (the member tier).** An admin grants a member specific
  indications; the grants are ``user_indication_assignment`` rows with an ACCESS role
  (``owner``/``analyst``/``viewer``). A member with NO grants sees everything — the
  restriction is opt-in, so an account nobody has touched behaves exactly as it did
  before this existed. Same convention as the ``view.*`` keys in ``app/permissions.py``
  ("no key at all means unrestricted").
* **Tenant membership (dormant).** A user with a non-NULL ``tenant_id`` is filtered to
  the tenant's grant, optionally narrowed by their own assignments. No tenants exist yet.

Admins are always ``ALL`` and are short-circuited before any lookup, so a stray grant row
can never restrict one.

The tenant substrate tables (``tenant_indication_grant``, ``user_indication_assignment``)
are Phase-0 raw-SQL tables, so they are queried via ``text()`` here. The ``scope_*`` clause
helpers compose into the query builders and the scope-gateway (``app/scope_gateway.py``);
a future scoped table registers its rule there.
"""
from __future__ import annotations

from fastapi import Depends, HTTPException, Request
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


# The ``user_indication_assignment`` roles that grant READ ACCESS. The fourth role,
# ``recipient``, is alert-email delivery -- never an entitlement, and never clobbered when
# grants are rewritten (see ``api/admin.py:set_user_indications``).
ACCESS_ROLES: tuple[str, ...] = ("owner", "analyst", "viewer")

_USER_GRANT_SQL = text(
    "SELECT indication FROM user_indication_assignment "
    "WHERE user_id = :u AND role IN ('owner', 'analyst', 'viewer')"
)


def user_granted_indications(db: Session, user) -> set[str]:
    """The indication keys explicitly granted to ``user`` -- empty set means no grants.

    The raw set, with no admin or back-compat interpretation applied; callers wanting the
    effective entitlement want ``visible_indications``. The admin API reads this to render
    which feeds are currently ticked for an account."""
    return set(db.execute(_USER_GRANT_SQL, {"u": str(user.id)}).scalars().all())


def visible_indications(db: Session, user) -> "set[str] | _All":
    """The set of indication keys ``user`` may read, or ``ALL`` (no filter).

    - admin -> ``ALL``, short-circuited before any lookup so a stray grant row can never
      restrict one.
    - platform-internal member (``tenant_id`` is None) -> their own grants, or ``ALL`` if
      they hold none. Restriction is opt-in, which is what makes this safe to ship to a
      live user base: an account nobody has touched behaves exactly as before.
    - tenant user -> the tenant's grant, narrowed by the user's own assignments
      (effective = tenant_grant ∩ (user_assignments or tenant_grant)).
    - tenant with no grant -> empty set (fail-closed: sees nothing)."""
    if getattr(user, "role", None) == UserRole.admin:
        return ALL

    user_keys = user_granted_indications(db, user)

    if getattr(user, "tenant_id", None) is None:
        # Platform-internal member. No grants means unrestricted -- the pre-feature
        # behavior every existing account keeps until an admin ticks a feed for them.
        return user_keys or ALL

    tenant_keys = set(db.execute(
        text("SELECT indication FROM tenant_indication_grant WHERE tenant_id = :t"),
        {"t": str(user.tenant_id)},
    ).scalars().all())
    if not tenant_keys:
        return set()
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


def require_entitled_feed_path(param: str = "feed_key"):
    """Router-level guard for a router whose EVERY route carries ``{param}`` in its path.

    Declared once in the ``APIRouter(dependencies=[...])`` list, it covers every current
    route and every route added later -- the failure mode these routers had was a new
    endpoint quietly skipping the check, and a router-level dependency cannot be forgotten.

    404s (never 403) with the SAME detail string the sibling registry check produces for a
    genuinely unknown key, so an un-entitled feed and a nonexistent one are
    indistinguishable -- no feed-existence oracle."""

    def _dep(request: Request, visible=Depends(get_visible_indications)) -> None:
        # Lazy: scope_gateway imports ALL from this module, so a top-level import cycles.
        from app.scope_gateway import ScopeError

        if param not in request.path_params:
            # FAIL CLOSED. A route on a guarded router that does not carry ``param`` is a
            # wiring error — either the param was renamed ({feed_key} -> {ind}) or the
            # route does not belong on this router. Treating that as "nothing to check"
            # made the guard a silent no-op for that route: the whole router would still
            # look covered while serving every feed to everyone. Raise rather than pass;
            # the CI section/param check catches this before it can ever ship.
            raise ScopeError(
                f"{request.url.path!r} is on a router guarded by "
                f"require_entitled_feed_path({param!r}) but declares no {{{param}}} path "
                f"param (has: {sorted(request.path_params)}). Rename the param or move "
                f"the route to an unguarded router."
            )
        key = (request.path_params.get(param) or "").upper()
        if key and visible is not ALL and key not in visible:
            raise HTTPException(status_code=404, detail=f"Unknown feed: {key}")

    return _dep


def require_indication_visible(visible, key, detail: str | None = None) -> None:
    """404 a caller requesting an indication outside its entitlement (mechanism #1).

    For endpoints keyed by a single indication (a feed, a trial-report export, an
    indication landscape view): the indication is visible iff ``key`` is in
    ``visible``. No-op for platform-internal/admin (``visible is ALL``). 404 (never
    403) so it is not an indication-existence oracle.

    ``detail`` MUST be the same message the endpoint's own registry check produces for a
    genuinely unknown key -- otherwise the two 404s differ and the endpoint becomes the
    very oracle the 404 was chosen to avoid. Found on staging: ``/feed/MASH`` answered
    "Unknown indication" while ``/feed/NOPE`` answered "Unknown feed: NOPE", so a
    restricted member could enumerate which feeds exist. Every caller pairs this with a
    different message, so the caller supplies it rather than this function guessing."""
    if visible is ALL:
        return
    if key not in visible:
        raise HTTPException(status_code=404, detail=detail or f"Unknown feed: {key}")

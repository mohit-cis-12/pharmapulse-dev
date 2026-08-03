"""The Tenant-Scope Enforcement Gateway — the single, fail-closed egress for every
tenant-scoped read (P1 §A / mechanism #1, r4-scope-gateway.md Part A).

Today scope is applied *per endpoint* by remembering to call a ``scope_*`` helper
(``app/entitlements.py``). That is opt-in, so every new read surface is a fresh chance
to forget it — exactly the "incomplete tenant-scope coverage" class. This module removes
the opt-in: the ONE place the rule "how is model X scoped" lives is ``SCOPE_RULES``, and
``scope_clause`` **fails closed** — a read with no ``visible`` token, or a scoped model with
no registered rule, RAISES rather than silently returning unfiltered rows. A future scoped
table cannot be read through the gateway until its author declares a rule here, and a single
CI test (r4 Part D) enumerates every router and asserts it routes through this gateway.

Behavior-preserving today: every user is platform-internal (``tenant_id is None``) →
``visible_indications`` returns ``ALL`` → ``scope_clause`` returns ``None`` (no filter).
Scoping switches on only for tenant users.

Scope of THIS module (P1 §A): the row-level scoped tables that exist today — articles,
trials, the therapy-area registry. The graph node-payload projection + scoped ``stats`` +
``scoped_descendants`` (r4 Parts B/C, closing K3.06/K3.10) depend on ``kg_edges.indications``
(added later by M4.01) and the graph build internals; they are deferred to the graph phase
and registered here then. See [[p1-implementation-progress]].
"""
from __future__ import annotations

from app.entitlements import ALL  # the no-scope sentinel (r1 §A)
from app.models.enrichment import ArticleAIAnalysis
from app.models.event import CuratedEvent
from app.models.feed_view import FeedMute, FeedView
from app.models.intelligence import Catalyst, LandscapeTrial, Signal
from app.models.source_feed import SourceFeed
from app.models.therapy_area import TherapyArea
from app.models.trial_change import TrialChange


def _trial_nct_subquery_for(visible):
    """The trial_indications nct subquery for the LandscapeTrial scope rule (P2 retire-the-1:1).
    Lazy import to keep the gateway free of an import-time dependency on the read module."""
    from app import membership
    return membership.trial_nct_subquery_for(visible)


class ScopeError(Exception):
    """A scoped read was attempted without a valid entitlement token, or for a model
    with no registered scope rule. Raised — never swallowed — so an unscoped read is a
    hard failure, not a silent full-table leak."""


# The registry of scoped tables and HOW each is scoped — the ONE place scope rules live.
# A model NOT in this registry cannot be projected by the gateway, so adding a new scoped
# table FORCES its author to declare a rule here (fail-closed; r4 Part D's CI test).
# Keyed by the ORM class ``__name__`` so the static CI enumeration can match by name.
SCOPE_RULES = {
    # articles/enrichment: visible iff ANY content indication is entitled (GIN array overlap).
    "ArticleAIAnalysis": lambda v: ArticleAIAnalysis.content_indications.op("&&")(list(v)),
    # trials: membership on the AUTHORITATIVE trial_indications plane (P2 "retire the 1:1") —
    # a tenant-isolation read reads the authority, not the soon-to-be-cache scalar (r9-X4).
    # Behavior-preserving today (seeded 1:1, gate-proven).
    "LandscapeTrial": lambda v: LandscapeTrial.nct_id.in_(_trial_nct_subquery_for(v)),
    # the registry itself: a tenant sees only the therapy areas it is granted.
    "TherapyArea": lambda v: TherapyArea.key.in_(list(v)),

    # ── member-tier additions ────────────────────────────────────────────────────────
    # Scalar `indication` intelligence rows. These are the surfaces a feed-restricted
    # member could otherwise enumerate: each list endpoint filtered only when an
    # ?indication= param happened to be supplied, so omitting it returned everything.
    "Catalyst": lambda v: Catalyst.indication.in_(list(v)),
    "Signal": lambda v: Signal.indication.in_(list(v)),
    "CuratedEvent": lambda v: CuratedEvent.indication.in_(list(v)),
    "TrialChange": lambda v: TrialChange.indication.in_(list(v)),
    # Per-feed config planes, keyed by `feed_key`. Routers that reach these by path param
    # are covered at the router level (`require_entitled_feed_path`); the rules exist so a
    # LIST query over them can be scoped, and so the coverage test can police them.
    "SourceFeed": lambda v: SourceFeed.feed_key.in_(list(v)),
    "FeedView": lambda v: FeedView.feed_key.in_(list(v)),
    "FeedMute": lambda v: FeedMute.feed_key.in_(list(v)),

    # DEFERRED to the graph phase (r4 Parts B/C, M4.01): "KgEdge" (kg_edges.indications &&),
    # plus scoped_node_dict / stats(visible) / scoped_descendants. KgNode is deliberately
    # never row-scoped — a node is visible only THROUGH an entitled edge (r4 fact 3).
}


def require_visible(visible):
    """Fail-closed guard: a scoped read MUST present a ``visible`` token (``set`` | ``ALL``).

    ``None`` means the caller never resolved an entitlement — deny by construction rather
    than fall through to an unfiltered query."""
    if visible is None:
        raise ScopeError("unscoped read denied: no `visible` entitlement token supplied")
    return visible


def scope_clause(model_name, visible):
    """The scope WHERE-clause for ``model_name``, or ``None`` for ``ALL`` (no filter).

    - ``visible is None``           -> ScopeError (fail-closed; see ``require_visible``).
    - ``visible is ALL``            -> ``None`` (admin / platform-internal; today's behavior).
    - model not in ``SCOPE_RULES``  -> ScopeError (a new scoped table must declare a rule).
    - otherwise                     -> the SQLAlchemy clause to ``.where(...)`` onto a query."""
    require_visible(visible)
    if visible is ALL:
        return None
    if model_name not in SCOPE_RULES:
        raise ScopeError(f"no scope rule registered for {model_name!r}")
    return SCOPE_RULES[model_name](visible)


def scope_query(stmt, model_name, visible):
    """Apply the gateway scope clause to a SELECT and return it. ``ALL`` passes through
    unfiltered (today's behavior); any other token narrows the query. This is the generic
    egress the query builders compose with — equivalent to the per-shape ``scope_*`` helpers
    in ``app/entitlements.py`` but driven by the central registry."""
    clause = scope_clause(model_name, visible)
    return stmt if clause is None else stmt.where(clause)

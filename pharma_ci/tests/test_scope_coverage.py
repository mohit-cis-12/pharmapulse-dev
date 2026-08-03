"""P1 §A — the Tenant-Scope Enforcement Gateway COVERAGE invariant (r4 Part D).

The keystone of mechanism #1: it converts "did the author remember to scope this
read?" from an un-checkable per-endpoint question into ONE enumerated assertion over
``app/api/*.py`` (a closed, discoverable set). A router that references a P1-scoped
model (ArticleAIAnalysis / LandscapeTrial / TherapyArea) MUST be exactly one of:

  (a) WIRED      — depends on ``get_visible_indications`` AND calls a gateway/scope_*
                   helper (``scope_query`` / ``scope_clause`` / ``scope_articles`` / …),
  (b) INTERNAL   — annotated ``# scope: internal`` (a reviewed decision that fleet-wide
                   reads are intentional for a genuinely internal/admin endpoint), or
  (c) DEBT       — listed in ``SCOPE_WIRING_PENDING``: the EXPLICIT, SHRINKING set of
                   routers not yet wired (so the gap is visible + tracked, never silent).

A NEW router that reads a scoped model and is none of (a)/(b)/(c) FAILS this test in CI
— that is the forcing function that closes the "incomplete tenant-scope coverage" class
(a new unscoped surface is a red test before merge, not a re-audit finding three rounds
later). Burn-down hygiene: a router still in ``SCOPE_WIRING_PENDING`` that has SINCE been
wired/annotated (or no longer reads a scoped model) ALSO fails — forcing its removal from
the debt list, so the list cannot go stale or mask a regression.

Also asserts every P1-scoped model has a ``SCOPE_RULES`` entry (a new scoped table forces
a rule). Pure static AST + substring scan, no DB. The residual (a raw-SQL / service-module
read a name-scan can't see, e.g. screening.py's LandscapeTrial read) is the documented
static-analysis limit (r4 §7), backstopped by the runtime scoping integration test.

    docker compose -p pharmaci_staging run --rm --no-deps api python tests/test_scope_coverage.py
"""
from __future__ import annotations

import ast
import pathlib
import sys

SCOPED_MODELS = {
    # P1 originals
    "ArticleAIAnalysis", "LandscapeTrial", "TherapyArea",
    # member-tier additions: every table a feed-restricted member could otherwise
    # enumerate. Adding a name here is what FORCES its routers to be wired.
    "Catalyst", "Signal", "CuratedEvent", "TrialChange",
    "SourceFeed", "FeedView", "FeedMute",
}
GATEWAY_MARKERS = (
    "scope_gateway", "scope_query", "scope_clause", "scope_articles",
    "scope_trials", "scope_feed_key", "scoped_node_dict", "require_article_visible",
    "require_indication_visible",
)
# A router whose EVERY route is keyed by a feed path param enforces entitlement once at
# the router (``require_entitled_feed_path``) instead of per-endpoint. That is complete
# coverage on its own -- such a router never needs to resolve `visible` in a handler.
#
# Match the APPLIED form, not the bare name: `from app.entitlements import
# require_entitled_feed_path` leaves the name in the file even after the dependency is
# deleted from the APIRouter(...) call, so matching the name alone reports a router as
# covered when its guard has been removed. Verified by deleting the dependency and
# confirming this test goes red.
ROUTER_GUARD_MARK = "Depends(require_entitled_feed_path"
INTERNAL_MARK = ("# scope: internal", "# scope-coverage: internal")

# Path params that name a feed. A route carrying one of these MUST be covered -- this is
# the route-level invariant (below), which catches the failure the model-level scan cannot:
# a NEW route that names a feed but reads a model nobody has registered yet.
FEED_PATH_PARAMS = ("{feed_key}", "{indication}")

# ── Section coverage (view.* keys) ────────────────────────────────────────────────
# Every router must be section-gated (`require_section`) or listed here with a REASON.
# Without this, a new router silently gets no section gate at all -- which is exactly how
# the view.* keys stayed frontend-only for so long. Adding a router forces the decision.
SECTION_EXEMPT: dict[str, str] = {
    # Not user-facing product surfaces.
    "auth.py": "login + /me — must work before any section is resolvable",
    "health.py": "unauthenticated liveness probe",
    "unsubscribe.py": "signed-token email opt-out, no session",
    # Admin-only routers: require_admin is strictly stronger than any section key.
    "admin.py": "require_admin at the router",
    "audit.py": "require_admin",
    "feature_flags.py": "require_admin",
    "scheduling.py": "require_admin",
    "onboarding.py": "require_admin on every route",
    # Genuinely shared across two or more sections — gating them to one would 403 the
    # others. Verified against the frontend call sites, not assumed.
    "sources.py": "News (SourcesPage) AND Console (SourcesView)",
    "search.py": "CommandPalette, reachable from every section",
    "notifications.py": "TopNav bell, rendered in every section",
    "watchlist.py": "/me/* — Brief, Competitors and Intelligence all read it",
    "therapy_areas.py": "the feed registry itself; useFeedKeys + Intelligence picker",
    "ontology.py": "vocabulary lookup used by Intelligence and the screener",
    "trial_page.py": "trial detail — linked from both News and Intelligence",
    "trial_changes.py": "News trial-changes page AND Intelligence trial views",
    "config_templates.py": "read by News config screens and the admin Indications tab",
    "export.py": "download endpoints invoked from several sections",
    "alert_rules.py": "admin Alert-rules tab plus per-user rules",
    "resolution.py": "admin Resolution tab; entity work spans sections",
    # Global settings screens, already permission-gated on write.
    "ai_settings.py": "global model config; config.ai_models on write",
    "transcription_settings.py": "global; config.ai_models on write",
    "source_allowlist.py": "single global row; config.allowlist on write",
    "source_health.py": "global source health; config.sources on write",
}

# ── The EXPLICIT debt list — routers that read a scoped model but are NOT YET wired ──
# Burned down router-by-router (the verified per-site plan is in
# DOCS/scaling-plan/wiring-plan-p1a.md). Remove a router from this set the moment it is
# wired; the hygiene check below FAILS if you forget. When this set is empty, §A wiring
# is complete.
SCOPE_WIRING_PENDING: set = set()   # burn-down COMPLETE — every scoped router is wired or annotated-internal

API_DIR = pathlib.Path(__file__).resolve().parents[1] / "app" / "api"


def _scoped_routers() -> dict:
    """Every app/api/*.py that references a scoped model, with its coverage signals."""
    out = {}
    for path in sorted(API_DIR.glob("*.py")):
        src = path.read_text(encoding="utf-8")
        try:
            tree = ast.parse(src)
        except SyntaxError:
            continue
        names = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)}
        reads = names & SCOPED_MODELS
        if not reads:
            continue
        out[path.name] = {
            "reads": sorted(reads),
            "has_visible": "get_visible_indications" in src,
            "uses_gateway": any(m in src for m in GATEWAY_MARKERS),
            "router_guard": ROUTER_GUARD_MARK in src,
            "internal": any(m in src for m in INTERNAL_MARK),
        }
    return out


def _route_paths(tree: ast.AST) -> list[tuple[str, str]]:
    """Every (decorator_target, route_path) declared in a module, via AST.

    AST, not a line scan: a decorator split across lines --
        @router.get(
            "/{feed_key}/x", response_model=...
        )
    -- is invisible to `line.startswith("@router.")`, and several already exist. The
    decorator target is returned too, so a route registered on a second router
    (``public_router``) is not mistaken for one on the guarded ``router``."""
    out: list[tuple[str, str]] = []
    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        for dec in node.decorator_list:
            call = dec if isinstance(dec, ast.Call) else None
            func = call.func if call else dec
            if not isinstance(func, ast.Attribute):
                continue
            target = getattr(func.value, "id", "")
            if not target.endswith("router"):
                continue
            if call and call.args and isinstance(call.args[0], ast.Constant):
                out.append((target, str(call.args[0].value)))
    return out


def _guard_params(tree: ast.AST) -> dict[str, str]:
    """{router_variable: guarded_param} for each require_entitled_feed_path(...) applied."""
    out: dict[str, str] = {}
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Assign) and isinstance(node.value, ast.Call)):
            continue
        tgt = node.targets[0]
        if not (isinstance(tgt, ast.Name) and getattr(node.value.func, "id", "") == "APIRouter"):
            continue
        for c in ast.walk(node.value):
            if (isinstance(c, ast.Call)
                    and getattr(c.func, "id", "") == "require_entitled_feed_path"):
                param = (str(c.args[0].value) if c.args and isinstance(c.args[0], ast.Constant)
                         else "feed_key")
                out[tgt.id] = param
    return out


def _feed_keyed_routes() -> dict:
    """Every app/api/*.py declaring a route whose path names a feed, with its coverage.

    The model-level scan above asks "does this file touch a scoped TABLE?". This asks the
    complementary question -- "does this file expose a route that NAMES a feed?" -- and
    catches the class of bug that produced /feed/{indication}/trial-changes: a route that
    mirrors a scoped route's shape but sits on a router nobody wired."""
    out = {}
    for path in sorted(API_DIR.glob("*.py")):
        src = path.read_text(encoding="utf-8")
        try:
            tree = ast.parse(src)
        except SyntaxError:
            continue
        routes = _route_paths(tree)
        hits = [f"{t}: {p}" for t, p in routes if any(fp in p for fp in FEED_PATH_PARAMS)]
        if not hits:
            continue
        out[path.name] = {
            "routes": hits,
            "covered": (ROUTER_GUARD_MARK in src)
            or ("get_visible_indications" in src and any(m in src for m in GATEWAY_MARKERS)),
            "internal": any(m in src for m in INTERNAL_MARK),
            "guard_params": _guard_params(tree),
            "all_routes": routes,
        }
    return out


def main() -> int:
    failures: list[str] = []
    routers = _scoped_routers()

    # Every scoped model must have a gateway rule (a new scoped table forces a rule).
    from app.scope_gateway import SCOPE_RULES
    missing_rules = SCOPED_MODELS - set(SCOPE_RULES)
    if missing_rules:
        failures.append(f"scoped models with no SCOPE_RULES entry: {sorted(missing_rules)}")

    wired, internal, pending, offenders = [], [], [], []
    for name, info in routers.items():
        if (info["has_visible"] and info["uses_gateway"]) or info["router_guard"]:
            wired.append(name)
        elif info["internal"]:
            internal.append(name)
        elif name in SCOPE_WIRING_PENDING:
            pending.append(name)
        else:
            offenders.append((name, info["reads"], "visible" if info["has_visible"] else "NO-visible",
                              "gateway" if info["uses_gateway"] else "NO-gateway"))

    # (a)/(b)/(c): every scoped router is wired, annotated-internal, or explicitly-tracked debt.
    if offenders:
        failures.append("UNSCOPED router(s) — route through scope_gateway (add `get_visible_indications` + a "
                        "scope_* call), annotate `# scope: internal`, or (transitionally) add to "
                        f"SCOPE_WIRING_PENDING: {offenders}")

    # Burn-down hygiene: a debt entry that is now covered (or no longer scoped) must be removed.
    stale = []
    for name in sorted(SCOPE_WIRING_PENDING):
        info = routers.get(name)
        if info is None:
            stale.append((name, "no longer reads a scoped model — remove from SCOPE_WIRING_PENDING"))
        elif (info["has_visible"] and info["uses_gateway"]) or info["router_guard"]:
            stale.append((name, "now WIRED — remove from SCOPE_WIRING_PENDING"))
        elif info["internal"]:
            stale.append((name, "now annotated internal — remove from SCOPE_WIRING_PENDING"))
    if stale:
        failures.append(f"stale SCOPE_WIRING_PENDING entries (burn-down hygiene): {stale}")

    # ── The route-level invariant: a route that NAMES a feed must be covered ──────────
    # Complements the model scan. A new `/feed/{indication}/whatever` on an unwired router
    # fails here even if the model it reads has no SCOPE_RULES entry yet.
    feed_routes = _feed_keyed_routes()
    route_offenders = [
        (name, info["routes"])
        for name, info in feed_routes.items()
        if not info["covered"] and not info["internal"] and name not in SCOPE_WIRING_PENDING
    ]
    if route_offenders:
        failures.append(
            "route(s) with a feed path param and NO entitlement check — add "
            f"`require_entitled_feed_path` at the router or `require_indication_visible` "
            f"in the handler: {route_offenders}"
        )
    print(f"feed-keyed routers: {len(feed_routes)} | covered: "
          f"{sum(1 for i in feed_routes.values() if i['covered'])}")

    # ── Guard/param agreement ────────────────────────────────────────────────────────
    # `require_entitled_feed_path("feed_key")` reads request.path_params["feed_key"]. If a
    # route on that router names the param anything else ({ind}, {key}), the guard finds
    # nothing to check. That used to pass the request straight through — a silent, total
    # bypass on a router the coverage scan still reported as covered. The guard now fails
    # closed at runtime, and this catches it statically so it never reaches a 500.
    param_mismatches = []
    for name, info in feed_routes.items():
        for router_var, param in info.get("guard_params", {}).items():
            for target, route_path in info.get("all_routes", []):
                if target != router_var:
                    continue  # a route on a different (e.g. public_) router
                if f"{{{param}}}" not in route_path:
                    param_mismatches.append((name, router_var, param, route_path))
    if param_mismatches:
        failures.append(
            "route(s) on a feed-guarded router that do NOT carry the guarded path param — "
            "the guard cannot see them (rename the param, or move the route to an "
            f"unguarded router): {param_mismatches}"
        )

    # ── The section-coverage invariant: every router is gated or explicitly exempt ────
    gated_sections, unclassified = {}, []
    for path in sorted(API_DIR.glob("*.py")):
        if path.name == "__init__.py":
            continue
        src = path.read_text(encoding="utf-8")
        # Match the APPLIED form; the bare name survives as an import after the
        # dependency is deleted, which would report a router as gated when it is not.
        if "Depends(require_section(" in src:
            try:
                tree = ast.parse(src)
            except SyntaxError:
                continue
            gated_sections[path.name] = sorted({
                c.args[0].value for c in ast.walk(tree)
                if isinstance(c, ast.Call) and getattr(c.func, "id", "") == "require_section"
                and c.args and isinstance(c.args[0], ast.Constant)
            })
        elif path.name not in SECTION_EXEMPT:
            unclassified.append(path.name)

    if unclassified:
        failures.append(
            "router(s) with NO section gate and no SECTION_EXEMPT entry — add "
            "`Depends(require_section(\"<section>\"))` to the APIRouter, or add the file to "
            f"SECTION_EXEMPT with the reason it is shared/internal: {sorted(unclassified)}"
        )

    # Hygiene: an exemption for a router that has SINCE been gated (or deleted) must go,
    # so the list cannot rot into a place where real gaps hide.
    stale_exempt = [
        name for name in sorted(SECTION_EXEMPT)
        if name in gated_sections or not (API_DIR / name).exists()
    ]
    if stale_exempt:
        failures.append(
            f"stale SECTION_EXEMPT entries (now gated, or file gone): {stale_exempt}"
        )

    # Multiple sections on one router is LEGITIMATE — require_section is ANY-of, for the
    # routers that genuinely serve two surfaces (/articles backs News and the Console;
    # /analytics/* backs Intelligence and Competitors). Report them so the pairing stays a
    # visible, reviewed decision rather than something that accretes.
    multi = {n: s for n, s in gated_sections.items() if len(s) > 1}
    if multi:
        print(f"  dual-section routers (ANY-of): {multi}")

    # Every section named must be a real key, or the gate can never pass.
    from app.permissions import SECTION_KEYS
    known = {k[len("view."):] for k in SECTION_KEYS}
    unknown = {n: [s for s in secs if s not in known]
               for n, secs in gated_sections.items()
               if any(s not in known for s in secs)}
    if unknown:
        failures.append(
            f"require_section() naming a section with no view.* key (can never pass): {unknown}"
        )

    print(f"section-gated routers: {len(gated_sections)} | "
          f"explicitly exempt: {len(SECTION_EXEMPT)} | unclassified: {len(unclassified)}")

    print(f"scoped routers: {len(routers)} | wired: {len(wired)} | internal: {len(internal)} | "
          f"pending/debt: {len(pending)}")
    if wired:
        print("  wired:   ", ", ".join(sorted(wired)))
    if internal:
        print("  internal:", ", ".join(sorted(internal)))
    print(f"  pending/debt ({len(pending)}):", ", ".join(sorted(pending)))
    print()
    if failures:
        for f in failures:
            print("[FAIL]", f)
        print(f"RESULT: FAIL ({len(failures)} failing)")
        return 1
    print("RESULT: PASS — every scoped router is wired, annotated-internal, or explicitly tracked as "
          "debt; no new unscoped surface; every scoped model has a gateway rule")
    return 0


if __name__ == "__main__":
    sys.exit(main())

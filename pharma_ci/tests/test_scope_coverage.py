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

SCOPED_MODELS = {"ArticleAIAnalysis", "LandscapeTrial", "TherapyArea"}  # the P1-live row-scoped tables
GATEWAY_MARKERS = (
    "scope_gateway", "scope_query", "scope_clause", "scope_articles",
    "scope_trials", "scope_feed_key", "scoped_node_dict",
)
INTERNAL_MARK = ("# scope: internal", "# scope-coverage: internal")

# ── The EXPLICIT debt list — routers that read a scoped model but are NOT YET wired ──
# Burned down router-by-router (the verified per-site plan is in
# DOCS/scaling-plan/wiring-plan-p1a.md). Remove a router from this set the moment it is
# wired; the hygiene check below FAILS if you forget. When this set is empty, §A wiring
# is complete.
SCOPE_WIRING_PENDING = {
    "alerts.py", "analytics.py", "article_alerts.py", "articles.py", "brief.py",
    "dashboard.py", "deals.py", "entities.py", "export.py", "feed.py",
    "intel_analytics.py", "investigators.py", "landscape.py", "position_watch.py",
    "review.py", "search.py", "therapy_areas.py", "trial_page.py", "watchlist.py",
}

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
            "internal": any(m in src for m in INTERNAL_MARK),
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
        if info["has_visible"] and info["uses_gateway"]:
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
        elif info["has_visible"] and info["uses_gateway"]:
            stale.append((name, "now WIRED — remove from SCOPE_WIRING_PENDING"))
        elif info["internal"]:
            stale.append((name, "now annotated internal — remove from SCOPE_WIRING_PENDING"))
    if stale:
        failures.append(f"stale SCOPE_WIRING_PENDING entries (burn-down hygiene): {stale}")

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

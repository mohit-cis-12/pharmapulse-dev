"""Member feed access — the entitlement-resolution contract (`visible_indications`).

Two halves:

  1. **Pure logic** (no DB, runs anywhere including a dev laptop). Drives
     ``visible_indications`` through a stub session and pins every branch. The
     load-bearing case is BACK-COMPAT: a member with no grants must resolve to ``ALL``.
     If that regresses, every existing account loses its feeds the moment this deploys —
     which is exactly the failure a staging smoke test is least likely to notice, because
     staging accounts tend to be granted.

  2. **Route wiring** (needs a DB; auto-skips without one). Asserts the routers wired for
     the member tier actually filter, and that an un-entitled feed 404s with the SAME
     detail string as an unknown one — no feed-existence oracle.

    docker compose -p pharmaci_staging run --rm --no-deps api python tests/test_member_feed_access.py
"""
from __future__ import annotations

import pathlib
import sys
import uuid

from app.entitlements import ALL, visible_indications
from app.models.user import UserRole

FAILURES: list[str] = []


def check(name: str, cond: bool, detail: str = "") -> None:
    print(f"  [{'PASS' if cond else 'FAIL'}] {name}" + (f"  ({detail})" if detail else ""))
    if not cond:
        FAILURES.append(name)


# ── stubs ─────────────────────────────────────────────────────────────────────────
class _Result:
    def __init__(self, rows): self._rows = rows
    def scalars(self): return self
    def all(self): return list(self._rows)


class StubSession:
    """Answers the two `text()` lookups `visible_indications` makes, and counts them."""

    def __init__(self, user_grants=(), tenant_grants=()):
        self.user_grants = list(user_grants)
        self.tenant_grants = list(tenant_grants)
        self.queries = 0

    def execute(self, stmt, params=None):
        self.queries += 1
        sql = str(stmt)
        if "user_indication_assignment" in sql:
            return _Result(self.user_grants)
        if "tenant_indication_grant" in sql:
            return _Result(self.tenant_grants)
        raise AssertionError(f"unexpected query: {sql}")


class StubUser:
    def __init__(self, role=UserRole.member, tenant_id=None):
        self.id = uuid.uuid4()
        self.role = role
        self.tenant_id = tenant_id


def test_resolution_logic() -> None:
    print("\nvisible_indications — resolution contract")

    # Admin: ALL, and short-circuited before any lookup so a stray grant row on an admin
    # account can never restrict them.
    db = StubSession(user_grants=["MASH"])
    admin = StubUser(role=UserRole.admin)
    check("admin -> ALL", visible_indications(db, admin) is ALL)
    check("admin costs zero queries", db.queries == 0, f"{db.queries} queries")

    # THE BACK-COMPAT CASE. Every account on the platform today has no grants.
    db = StubSession(user_grants=[])
    check(
        "member with NO grants -> ALL (restriction is opt-in)",
        visible_indications(db, StubUser()) is ALL,
    )

    # The feature itself.
    db = StubSession(user_grants=["BC_HRP"])
    check(
        "member granted BC_HRP -> {BC_HRP}",
        visible_indications(db, StubUser()) == {"BC_HRP"},
    )

    db = StubSession(user_grants=["BC_HRP", "MASH"])
    check(
        "member granted two feeds -> both",
        visible_indications(db, StubUser()) == {"BC_HRP", "MASH"},
    )

    # Tenant path (dormant, but must not regress).
    tenant = StubUser(tenant_id=uuid.uuid4())
    db = StubSession(user_grants=["MASH"], tenant_grants=["MASH", "AUD"])
    check(
        "tenant user -> tenant grant INTERSECT own grants",
        visible_indications(db, tenant) == {"MASH"},
    )

    db = StubSession(user_grants=[], tenant_grants=["MASH", "AUD"])
    check(
        "tenant user with no own grants -> the whole tenant grant",
        visible_indications(db, tenant) == {"MASH", "AUD"},
    )

    db = StubSession(user_grants=["MASH"], tenant_grants=[])
    check(
        "tenant with NO grant -> empty set (fail-closed)",
        visible_indications(db, tenant) == set(),
    )


def test_router_guard_end_to_end() -> None:
    """The router guard, exercised through real routes with a stub session (no DB).

    `require_entitled_feed_path` reads the feed key off `request.path_params` inside a
    ROUTER-level dependency. That it is populated at that point is the assumption 20
    endpoints rest on, so it is asserted against the real routers rather than reasoned
    about. MASH is used as the entitled key because it is in the registry's offline
    fallback list — with a stubbed session the handler then accepts it and fails later on
    the dead DB, so any non-404 proves the guard let the request through. A key NOT in the
    fallback (e.g. BC_HRP) would 404 in the handler for its own reason and, because both
    paths deliberately return the same message, would make this test read as a false pass.
    """
    print("\nrouter guard (end-to-end, no DB)")
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from app.api import feed_config, feed_views, filter_config
    from app.database import get_db
    from app.dependencies import get_current_user
    from app.entitlements import get_visible_indications

    app = FastAPI()
    for mod in (feed_config, filter_config, feed_views):
        app.include_router(mod.router)
    app.dependency_overrides[get_current_user] = lambda: object()
    app.dependency_overrides[get_db] = lambda: None
    app.dependency_overrides[get_visible_indications] = lambda: {"MASH"}
    client = TestClient(app, raise_server_exceptions=False)

    cases = [
        ("/feeds/MASH/recipients", False, "feed_config: entitled passes the guard"),
        ("/feeds/AUD/recipients", True, "feed_config: un-entitled 404s"),
        ("/feeds/NOPE/recipients", True, "feed_config: unknown 404s"),
        ("/feeds/MASH/filter", False, "filter_config: entitled passes"),
        ("/feeds/AUD/filter", True, "filter_config: un-entitled 404s"),
        ("/feed/MASH/views", False, "feed_views ({indication}): entitled passes"),
        ("/feed/AUD/views", True, "feed_views ({indication}): un-entitled 404s"),
    ]
    for path, want_404, label in cases:
        code = client.request("GET", path).status_code
        check(label, (code == 404) if want_404 else (code != 404), f"HTTP {code}")

    # No existence oracle. The two 404s come from DIFFERENT code paths — the guard
    # ("you may not see this feed") and the handler's registry check ("no such feed") —
    # and they must be indistinguishable. Comparing two guard-rejected keys would only
    # compare the guard to itself, so entitle a key that does not exist: the guard then
    # passes it through and the handler produces the other message.
    #
    # Compare templates rather than rendered strings; both echo the caller's own key,
    # which reveals nothing they did not just send.
    guard_client = TestClient(app, raise_server_exceptions=False)
    app.dependency_overrides[get_visible_indications] = lambda: {"MASH", "GHOST"}

    def template(path: str, key: str) -> str:
        try:
            rendered = str(guard_client.request("GET", path).json().get("detail", ""))
        except Exception:  # noqa: BLE001
            return "<non-json>"
        return rendered.replace(key, "{key}")

    from_guard = template("/feeds/AUD/recipients", "AUD")      # entitled? no  -> guard
    from_handler = template("/feeds/GHOST/recipients", "GHOST")  # entitled? yes -> handler
    check(
        "guard and registry 404s are indistinguishable (no existence oracle)",
        from_guard == from_handler and "{key}" in from_guard,
        f"guard={from_guard!r} handler={from_handler!r}",
    )
    app.dependency_overrides[get_visible_indications] = lambda: {"MASH"}


def test_no_indication_existence_oracle() -> None:
    """An un-entitled feed and a nonexistent one must answer identically.

    Both are 404 by design, but the DETAIL strings also have to match, and they did not:
    found on staging, /feed/MASH answered "Unknown indication" (from
    require_indication_visible) while /feed/NOPE answered "Unknown feed: NOPE" (from the
    registry check). A restricted member could diff the two and enumerate every feed that
    exists — the exact leak the 404-not-403 choice was made to prevent.

    Every caller pairs the check with a different message, so the caller now supplies it.
    This asserts the pairing at each call site.
    """
    print("\nno indication-existence oracle")
    import re

    from app.entitlements import require_indication_visible

    # (file, the message the ENTITLEMENT check raises, the message the REGISTRY check raises)
    sites = [
        ("app/api/feed.py", 'require_indication_visible(visible, key, f"Unknown feed: {indication}")',
         'detail=f"Unknown feed: {indication}"'),
        ("app/api/export.py", 'require_indication_visible(visible, ind, f"Unknown indication: {indication}")',
         'detail=f"Unknown indication: {indication}"'),
        ("app/api/therapy_areas.py", 'require_indication_visible(visible, key.strip().upper(), "Therapy area not found.")',
         'detail="Therapy area not found."'),
    ]
    root = pathlib.Path(__file__).resolve().parents[1]
    for rel, entitlement_call, registry_msg in sites:
        src = (root / rel).read_text(encoding="utf-8")
        check(f"{rel}: entitlement 404 passes an explicit message",
              entitlement_call in src)
        check(f"{rel}: it matches the registry 404's message",
              registry_msg in src)

    # And the default, for callers with no sibling registry check, matches the guard's.
    try:
        require_indication_visible({"BC_HRP"}, "MASH")
    except Exception as exc:  # noqa: BLE001
        detail = str(getattr(exc, "detail", ""))
        check("default detail uses the shared 'Unknown feed: {key}' shape",
              bool(re.fullmatch(r"Unknown feed: \w+", detail)), repr(detail))


def test_guard_fails_closed_on_misconfiguration() -> None:
    """A route that does not carry the guarded path param must DENY, not pass.

    `require_entitled_feed_path("feed_key")` reads request.path_params["feed_key"]. If a
    route on that router names its param anything else, the guard finds nothing to check.
    It used to treat that as "no feed to gate" and let the request through — a silent,
    total bypass on a router that every static check still reported as covered.

    Asserted at runtime here, and statically in test_scope_coverage (guard/param
    agreement), because the runtime behaviour alone would only surface as a 500 in prod.
    """
    print("\nguard fails closed on a misconfigured route")
    from fastapi import APIRouter, Depends, FastAPI
    from fastapi.testclient import TestClient

    from app.database import get_db
    from app.dependencies import get_current_user
    from app.entitlements import get_visible_indications, require_entitled_feed_path

    r = APIRouter(prefix="/probe",
                  dependencies=[Depends(require_entitled_feed_path("feed_key"))])

    @r.get("/{ind}/wrong-param-name")
    def _wrong(ind: str) -> dict:
        return {"leaked": ind}

    @r.get("/{feed_key}/right")
    def _right(feed_key: str) -> dict:
        return {"ok": feed_key}

    app = FastAPI()
    app.include_router(r)
    app.dependency_overrides[get_db] = lambda: None
    app.dependency_overrides[get_current_user] = lambda: object()
    app.dependency_overrides[get_visible_indications] = lambda: {"MASH"}
    client = TestClient(app, raise_server_exceptions=False)

    code = client.get("/probe/AUD/wrong-param-name").status_code
    check("misconfigured route does NOT return the un-entitled feed", code != 200, f"HTTP {code}")
    check("correctly-named param still gates", client.get("/probe/AUD/right").status_code == 404)
    check("correctly-named param still allows", client.get("/probe/MASH/right").status_code == 200)


def test_session_free_routes_stay_session_free() -> None:
    """Routes authenticated by a token IN THE PATH must never require a session.

    Two endpoints are deliberately session-free: the tokenised `.ics` calendar feed that
    Google/Outlook/Apple poll, and the public shared-collection link. Both are polled by
    clients that send NO Authorization header.

    Adding a router-level dependency to their router silently breaks them: it pulls in
    get_current_user (auto_error=True), which 401s BEFORE the handler, so the token is
    never read. Nothing in the app surfaces that — a calendar just quietly stops updating —
    so it is asserted here. Both live on a separate ungated `public_router` for this reason.
    """
    print("\nsession-free routes (no Authorization header)")
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from app.api import catalysts, collections
    from app.database import get_db

    app = FastAPI()
    for r in (catalysts.router, catalysts.public_router,
              collections.router, collections.public_router):
        app.include_router(r)
    app.dependency_overrides[get_db] = lambda: None
    client = TestClient(app, raise_server_exceptions=False)

    for path in ("/catalysts/subscribe/faketoken/calendar.ics",
                 "/collections/shared/faketoken"):
        code = client.get(path).status_code
        # Any status but 401 proves the handler was reached and the token was evaluated.
        check(f"{path} does not require a session", code != 401, f"HTTP {code}")

    # ...while the ordinary session routes on the SAME prefix stay protected.
    for path in ("/catalysts", "/collections"):
        code = client.get(path).status_code
        check(f"{path} still requires a session", code == 401, f"HTTP {code}")


def test_route_wiring() -> None:
    """Needs a live DB — skipped when one is not reachable."""
    print("\nroute wiring (DB-backed)")
    try:
        from app.database import SessionLocal
        db = SessionLocal()
        db.execute(__import__("sqlalchemy").text("SELECT 1"))
    except Exception as exc:  # noqa: BLE001
        print(f"  [SKIP] no database reachable ({type(exc).__name__}) — run this in the container")
        return

    from fastapi import HTTPException

    from app.entitlements import require_entitled_feed_path, require_indication_visible
    from app.indications import get_enabled_keys

    keys = sorted(get_enabled_keys(db))
    if len(keys) < 2:
        print(f"  [SKIP] need >= 2 enabled feeds to test exclusion (found {keys})")
        db.close()
        return
    held, other = keys[0], keys[1]
    visible = {held}

    def status_of(fn) -> int | None:
        try:
            fn()
            return None
        except HTTPException as exc:
            return exc.status_code

    check(
        f"held feed {held} passes require_indication_visible",
        status_of(lambda: require_indication_visible(visible, held)) is None,
    )
    check(
        f"un-held feed {other} 404s (not 403 — no existence oracle)",
        status_of(lambda: require_indication_visible(visible, other)) == 404,
    )

    # The router guard must answer identically for "not yours" and "does not exist",
    # otherwise the error text itself enumerates the registry.
    class _Req:
        def __init__(self, key): self.path_params = {"feed_key": key}

    guard = require_entitled_feed_path("feed_key")

    def detail_for(key: str) -> str | None:
        try:
            guard(_Req(key), visible)
            return None
        except HTTPException as exc:
            return str(exc.detail)

    # Compare the message TEMPLATES, not the rendered strings. Both echo the caller's own
    # key, so the rendered forms differ by construction and a literal == can never hold —
    # this assertion was unconditionally false and had never executed (the DB half skips
    # on a dev laptop), so it would have gone red the first time CI ran it.
    unknown_detail = detail_for("NOPE_NOT_A_FEED")
    other_detail = detail_for(other)
    unknown_tpl = unknown_detail.replace("NOPE_NOT_A_FEED", "{key}") if unknown_detail else None
    other_tpl = other_detail.replace(other, "{key}") if other_detail else None
    check(
        "router guard: un-entitled and unknown feeds are indistinguishable",
        other_tpl is not None and other_tpl == unknown_tpl,
        f"{other_tpl!r} vs {unknown_tpl!r}",
    )
    check(
        "router guard lets a held feed through",
        detail_for(held) is None,
    )

    db.close()


def main() -> int:
    test_resolution_logic()
    test_router_guard_end_to_end()
    test_no_indication_existence_oracle()
    test_guard_fails_closed_on_misconfiguration()
    test_session_free_routes_stay_session_free()
    test_route_wiring()
    print()
    if FAILURES:
        print(f"RESULT: FAIL ({len(FAILURES)}): {', '.join(FAILURES)}")
        return 1
    print("RESULT: PASS — entitlement resolution and route wiring behave as specified")
    return 0


if __name__ == "__main__":
    sys.exit(main())

# Authentication, Multi-Tenancy & Permissions (RBAC)
> As of 2026-06-18. Part of the PharmaPulse CI Platform Architecture handbook.

## In one paragraph (plain English)
This is the platform's front door and its rulebook for "who is allowed to see and do what." When someone opens the app they have to **sign in** with an email and password. The system checks the password, and if it's right, hands back a **signed pass** (a token) that proves who they are for the next several hours. Every time the app asks the server for data, it shows that pass. The server then decides three things: *is this a real, active user?* (authentication), *which buttons and tabs are they allowed to use?* (permissions / roles), and — for future paying customers — *which slice of the data belongs to their company?* (multi-tenancy). There's also a **logbook** that records every administrative change, so you can answer "who changed this, and when?"

## Why it exists
Two reasons, one for today and one for tomorrow.

- **Today (a small internal team):** The product holds valuable, curated competitive-intelligence data and lets users change expensive settings (AI model keys, scraping sources, alert recipients). You don't want the public reaching it, and you don't want a junior teammate accidentally rewriting the AI configuration or seeing sections that aren't theirs. So you need logins, an **admin** who controls accounts, and **members** whose powers can be dialed up or down.
- **Tomorrow (selling to multiple pharma companies):** If Company A and Company B both use the platform, Company A must *never* see Company B's data. The groundwork for that — the **tenant** concept and per-customer data isolation — is already built into the code, even though every current user is still "internal" (sees everything). The chapter is honest about which parts are live versus laid-in-but-dormant.

## How it works, step by step

### A. Logging in (authentication)
1. The user types email + password into the **Login screen** ([LoginScreen.tsx](src/auth/LoginScreen.tsx)).
2. The browser sends them to `POST /auth/login` ([auth.py](pharma_ci/app/api/auth.py)).
3. Before checking the password, the server checks a **brute-force throttle**: it counts failed attempts per (email, IP address) in **Redis** (a fast in-memory store). After 5 failures in 15 minutes, further tries get an HTTP 429 ("too many requests"). Crucially this "**fails open**" — if Redis is down, login is never blocked, only the protection is.
4. The server looks up the user by email, confirms the account is **active**, and runs `verify_password` ([security.py](pharma_ci/app/security.py)). Passwords are stored as a **bcrypt hash** (a one-way scramble), never as plain text. The check is constant-time so attackers can't guess by timing.
5. If anything is wrong it returns one **generic** message — *"Incorrect email or password"* — never revealing whether the email exists (so the login page can't be used to harvest valid emails).
6. On success it issues a **JWT** (JSON Web Token — a small, signed text blob) via `create_access_token`. The token's `sub` ("subject") field is the user's ID, and it expires after `auth_token_ttl_hours`. It is signed with a secret key (`auth_secret_key`) using **HS256**, so the server can later verify it wasn't tampered with.
7. It also records login timestamps: it shifts `last_login_at` into `previous_login_at`, so the **Morning Brief** can show "what's new since you last logged in."

```
Browser (LoginScreen)
   │  email + password
   ▼
POST /auth/login ──► throttle check (Redis) ──► verify_password (bcrypt)
   │                                                   │ ok
   │  401 generic error                                ▼
   │◄──── on failure ────                      create_access_token → JWT
   ▼
Browser stores JWT, sends "Authorization: Bearer <jwt>" on every request
```

### B. Staying logged in (sessions)
8. The browser keeps the JWT and sends it on every API call as an `Authorization: Bearer <jwt>` header.
9. On the server, the dependency `get_current_user` ([dependencies.py](pharma_ci/app/dependencies.py)) decodes/verifies the token, extracts the user ID, loads that user from the database, and rejects anyone whose account is missing or deactivated.
10. The frontend's **AuthProvider** ([AuthContext.tsx](src/auth/AuthContext.tsx)) calls `GET /me` to fetch the user's identity and **effective permissions**, which drives what the UI shows. **AuthGate** ([AuthGate.tsx](src/auth/AuthGate.tsx)) shows a spinner while loading, the Login screen if signed out, or the app if signed in.

### C. What you're allowed to do (RBAC)
11. There are two real roles: **admin** (every power, implicitly) and **member** (powers granted individually). `require_admin` blocks non-admins from admin routes; `require_permission("config.sources")` blocks members who lack a specific key.
12. A member's powers come from a list of **permission keys** stored on their account (`User.permissions`), defined in [permissions.py](pharma_ci/app/permissions.py). There are two kinds:
    - **Edit permissions** (e.g. `config.ai_models`, `content.templates`) — these *add* the right to change a specific configuration surface.
    - **Section keys** (`view.news`, `view.brief`, …) — these *restrict* which top-nav tabs a member can see.
13. The **section-visibility rule** is deliberately backward-compatible: a member with *no* `view.*` keys at all sees *every* section (the "full access" default). The moment an admin ticks even one section, the member is restricted to only the ticked ones. Admins always see everything.

### D. Whose data is it (multi-tenancy)
14. Every user row has a `tenant_id` column ([user.py](pharma_ci/app/models/user.py)). **`NULL` = platform-internal** = sees all data. Every current user is `NULL` today.
15. When a user belongs to a tenant, `visible_indications` ([entitlements.py](pharma_ci/app/entitlements.py)) computes the set of **indications** (disease areas, e.g. "MASH") that user may read: the tenant's granted indications, optionally narrowed further by that individual user's own assignments ([user_indication_assignment.py](pharma_ci/app/models/user_indication_assignment.py)).
16. That visibility set is then applied at the **database query layer** by the **Scope Gateway** ([scope_gateway.py](pharma_ci/app/scope_gateway.py)) — so a tenant only ever gets rows for indications they're entitled to. This is **fail-closed**: a scoped read with no visibility token, or for a table with no registered rule, *raises an error* rather than leaking the full table.

### E. The logbook (audit)
17. When an admin changes something sensitive (e.g. creating/renaming/deleting an indication), `audit.record(...)` ([audit.py](pharma_ci/app/audit.py)) writes a row to `admin_audit_log` ([models/audit.py](pharma_ci/app/models/audit.py)). `GET /admin/audit-log` ([api/audit.py](pharma_ci/app/api/audit.py)) lists recent actions in the Admin panel.

## Key components & files

| Component | What it does | Where it lives (file) |
| --- | --- | --- |
| Password hashing & tokens | bcrypt password hashing; issues/decodes signed JWT session tokens; also issues special non-expiring tokens for unsubscribe and calendar links | [security.py](pharma_ci/app/security.py) |
| Login endpoint | `POST /auth/login` + `GET /me`; brute-force throttle in Redis (5 fails / 15 min / email+IP); generic error to avoid email enumeration | [api/auth.py](pharma_ci/app/api/auth.py) |
| Auth dependencies | `get_current_user`, `require_admin`, `require_permission(key)` — the FastAPI guards every protected endpoint declares | [dependencies.py](pharma_ci/app/dependencies.py) |
| Permission catalogue | The canonical list of permission keys (edit + section) and labels; `sanitize()` drops unknown keys | [permissions.py](pharma_ci/app/permissions.py) |
| User model | The `users` table: email, role, `password_hash`, `permissions` (JSONB), `is_active`, `tenant_id`, login timestamps; `has_permission()` | [models/user.py](pharma_ci/app/models/user.py) |
| Entitlements | `visible_indications()` — the single read-path filter; the `scope_*` clause helpers; `ALL` sentinel = no scoping | [entitlements.py](pharma_ci/app/entitlements.py) |
| Scope Gateway | The single, fail-closed egress for tenant-scoped reads; `SCOPE_RULES` registry says how each table is scoped | [scope_gateway.py](pharma_ci/app/scope_gateway.py) |
| Membership read-path | Reads the authoritative `article_feeds` / `trial_indications` membership planes that scoping filters against | [membership.py](pharma_ci/app/membership.py) |
| Per-indication assignments | `user_indication_assignment` table: per-user grants (owner/analyst/viewer) and per-user alert recipient rows (to/bcc) | [models/user_indication_assignment.py](pharma_ci/app/models/user_indication_assignment.py) |
| Admin API | Admin-only account & permission management: create/update/delete users, toggle keys, manage email suppressions; guard rails against locking out the last admin | [api/admin.py](pharma_ci/app/api/admin.py) |
| Audit helper + API | `record()` writes one audit row best-effort; `GET /admin/audit-log` lists recent admin actions | [audit.py](pharma_ci/app/audit.py), [api/audit.py](pharma_ci/app/api/audit.py) |
| Audit log model | The `admin_audit_log` table (action, target, detail, who, when) | [models/audit.py](pharma_ci/app/models/audit.py) |
| First-admin bootstrap | Idempotent setup: ensures RBAC columns/enum exist and seeds the first admin from `ADMIN_EMAIL`/`ADMIN_PASSWORD` | [scripts/setup_auth.py](pharma_ci/scripts/setup_auth.py) |
| Tenant substrate | Creates `tenants` and `tenant_indication_grant` tables and the `users.tenant_id` column | [scripts/create_tenant_tables.py](pharma_ci/scripts/create_tenant_tables.py) |
| Audit chain columns | Adds `seq`, `prev_hash`, `row_hash` columns + unique index to make the audit log a tamper-evident chain (DDL only — see gotchas) | [scripts/add_audit_chain_columns.py](pharma_ci/scripts/add_audit_chain_columns.py) |
| Password recovery | CLI to reset an admin password and clear the throttle — the way back in if locked out | [scripts/reset_admin_password.py](pharma_ci/scripts/reset_admin_password.py) |
| Frontend auth context | `useAuth()`, `can()`, `canViewSection()`, `isAdmin`, `isRestricted`; reacts to 401s | [auth/AuthContext.tsx](src/auth/AuthContext.tsx) |
| Frontend gate / login | Spinner / login / app routing; the sign-in form | [auth/AuthGate.tsx](src/auth/AuthGate.tsx), [auth/LoginScreen.tsx](src/auth/LoginScreen.tsx) |
| Admin panel | The Team & Access UI: create users, role radios, permission/section matrix, the audit log view | [auth/AdminPanel.tsx](src/auth/AdminPanel.tsx) |
| Resolution queue | An admin sub-view (gated by `config.entity_resolution`) for deciding ambiguous entity matches | [auth/ResolutionQueue.tsx](src/auth/ResolutionQueue.tsx) |
| Section gating | `canAccessMode` / `MODE_SECTION` map top-nav modes to `view.*` sections and bounce restricted users off disallowed tabs | [App.tsx](src/App.tsx) (lines ~78-120) |

## Key concepts & terms

- **Authentication** — proving *who you are* (the login + token check).
- **Authorization / RBAC (Role-Based Access Control)** — deciding *what you may do*, based on your role and permission keys.
- **JWT (JSON Web Token)** — a compact, signed text token the server hands you at login; you present it on every request. It's *stateless* — the server doesn't store sessions, it just re-verifies the signature each time.
- **HS256** — the signing algorithm (a shared secret key, `auth_secret_key`, signs and verifies the JWT). Anyone with that secret can mint tokens, so it must be kept private.
- **bcrypt** — the password-hashing algorithm. One-way: you can verify a password but can't reverse the hash back to the password. Note: bcrypt only hashes the first 72 bytes of input (the code truncates to avoid an error on long passwords).
- **Bearer token** — the standard header format: `Authorization: Bearer <jwt>`.
- **Tenant** — one customer organization. `tenant_id = NULL` means "platform-internal" (the team), which sees all data.
- **Multi-tenancy** — one shared application instance serving many isolated customers, each seeing only their own data.
- **Indication** — a disease/therapy area (e.g. MASH, "Breast Cancer HR+/HER2-"). The unit of data entitlement: tenants are granted indications.
- **Entitlement / `visible_indications`** — the computed set of indications a user is allowed to read. The `ALL` sentinel means "no filter" (admin / internal).
- **Scope Gateway / fail-closed** — the single chokepoint that filters tenant reads. "Fail-closed" means: if it's unsure how to scope something, it *blocks* (errors) rather than risk leaking data.
- **Member vs. admin** — the two live roles. (`reviewer`/`reader` exist in the enum for legacy compatibility but the Admin UI only offers admin/member.)
- **Section key (`view.*`)** — a permission that *hides* a top-nav tab from a member. No `view.*` keys = full access.
- **Audit log** — the append-only record of admin changes (`admin_audit_log`).
- **Hash chain (tamper-evident)** — a scheme where each log row carries a fingerprint of the previous one, so deleting or editing any row breaks the chain and is detectable. (Columns exist; chain-writing is not yet implemented — see gotchas.)

## How it connects to the rest of the platform

- **Feeds out into nearly everything.** Almost every API router declares `get_current_user`, `require_admin`, or `require_permission` as a dependency (306 such usages across 56 router files). So this subsystem is the gatekeeper in front of News, Brief, Competitors, Intelligence, Workflows, etc.
- **Feeds the Feed/Ingestion subsystem (data isolation).** The `scope_*` helpers and Scope Gateway filter article and trial reads against the **authoritative membership planes** (`article_feeds`, `trial_indications`) read via [membership.py](pharma_ci/app/membership.py). That's how a tenant would only see articles/trials for their entitled indications.
- **Feeds the Morning Brief.** Login timestamps (`last_login_at` / `previous_login_at`) let the Brief show "what changed since last login."
- **Feeds Email/Alerts (recipients).** `user_indication_assignment` rows with `role='recipient'` and `channel='to'|'bcc'` drive who gets which indication's alert emails (UNIONed with the legacy `feed_recipients` table, gated by a feature flag).
- **Connects to the Therapy-Area / Onboarding subsystem.** New indications and tenant grants are created there; deleting/renaming an indication writes audit rows. The Resolution Queue ties into the Entity-Resolution subsystem.
- **Depends on Redis** (brute-force throttle) and **Postgres** (users, tenants, audit). Bootstrapped by the `scripts/setup_auth.py` / `create_tenant_tables.py` init chain on container startup.

## Current state, gotchas & risks

**Solid for a small internal team:**
- Passwords are properly bcrypt-hashed and never stored or logged in plaintext.
- Login is brute-force throttled and returns a single generic error (no email enumeration).
- Last-admin guard rails are thorough: you can't demote, deactivate, delete, or self-lock the last admin ([api/admin.py](pharma_ci/app/api/admin.py)).
- There's a real recovery path if you get locked out ([scripts/reset_admin_password.py](pharma_ci/scripts/reset_admin_password.py)).

**Gotchas and honest caveats:**
- **The audit "tamper-evident hash chain" is NOT actually wired up.** The columns `seq`, `prev_hash`, `row_hash` and the unique index exist in the database ([scripts/add_audit_chain_columns.py](pharma_ci/scripts/add_audit_chain_columns.py)), but `audit.record()` ([audit.py](pharma_ci/app/audit.py)) only writes the base columns (action/target/detail/who). No code computes a `row_hash` or links `prev_hash`. So today the audit log is a plain append-only table, not yet tamper-evident. This is a half-built feature — important to flag.
- **JWTs cannot be revoked before they expire.** Tokens are *stateless*. If you deactivate or delete a user, their already-issued token keeps working until it expires (`auth_token_ttl_hours`). `get_current_user` does re-check `is_active` on every request, so deactivation *does* take effect immediately on the next call — that mitigates it. But there's no token blacklist; rotating `auth_secret_key` is the only way to invalidate *all* tokens at once.
- **Multi-tenancy is built but dormant.** Every user is `tenant_id = NULL` today, so `visible_indications` returns `ALL` and the Scope Gateway is a no-op pass-through. The plumbing (tenants table, grants, fail-closed gateway, scope rules) is real and unit-proven, but it has never run "hot" with an actual tenant in production. The first paying customer is the real test.
- **Scope coverage is partly opt-in.** Historically each endpoint had to *remember* to call a `scope_*` helper — easy to forget on a new read surface ("incomplete tenant-scope coverage"). The Scope Gateway exists to remove that opt-in, but the graph/stats reads are explicitly **deferred** and not yet registered (see the `SCOPE_RULES` comments). So tenant isolation is not yet provably complete across *every* read path.
- **Non-expiring special tokens.** `create_unsubscribe_token` and `create_calendar_token` ([security.py](pharma_ci/app/security.py)) embed an email/user-id and **never expire**. They grant narrow read-only access (unsubscribe, the global catalyst calendar), but a leaked calendar URL works forever until the signing secret rotates.
- **Throttle fails open.** If Redis is unavailable, brute-force protection silently turns off (by design — login must not break). Acceptable for now, but worth knowing.
- **Frontend gating is convenience, not security.** `can()` / `canViewSection()` hide buttons and tabs, but the real enforcement is server-side (`require_permission` / `require_admin`). Hiding a tab is not the same as protecting the data behind it — the server is what protects it.
- **Single shared secret.** All token security rests on `auth_secret_key`. If it leaks, anyone can forge a valid admin token. (Note: per the team's migration memory, secrets were regenerated after a laptop migration — confirm the current secret is strong and not committed to git.)

## What to know for the tech meeting

- **"We have real auth: bcrypt-hashed passwords, signed JWT sessions, and brute-force throttling on login."** Solid baseline for a small team.
- **"Roles are admin and member; members get fine-grained permission keys — both 'edit' powers and 'which tabs you can see'."** The Admin panel's matrix is where that's set.
- **"Multi-tenancy is built into the schema (tenant_id, tenant grants, a fail-closed scope gateway) but every user is currently 'internal' and sees everything. It's groundwork for selling to multiple pharma companies."** Be clear it's dormant, not live.
- **"Data isolation is enforced at the query layer through one Scope Gateway, not scattered per endpoint — and it fails closed."** This is the right architectural pattern; the open question is *coverage*.
- **"The audit log records who changed what. The tamper-evident hash chain is scaffolded in the database but not yet computed by the app."** Don't overclaim it as tamper-proof.
- Likely question: **"Can you revoke a session immediately?"** → Honest answer: deactivating a user blocks them on their next request (we re-check `is_active`), but the JWT itself isn't blacklisted and expires on its own; a full mass-revoke means rotating the signing key.
- Likely question: **"Is tenant isolation fully tested?"** → The mechanism is unit-proven and behavior-preserving today, but it has never run with a real second tenant, and a few read paths (graph/stats) aren't yet registered in the gateway.
- Likely question: **"How do you bootstrap or recover the admin?"** → `setup_auth.py` seeds the first admin from env vars on startup (never overwrites an existing one); `reset_admin_password.py` is the lockout recovery, and it also clears the login throttle.
- Likely question: **"What protects against credential stuffing / lockout?"** → Redis throttle (5/15-min per email+IP), generic error messages, and the last-admin guard rails. It fails open if Redis is down.
- Likely talking point: **"Frontend permission checks are UX only; the FastAPI dependencies are the real enforcement on every endpoint."** Good to say proactively — it shows you understand where security actually lives.

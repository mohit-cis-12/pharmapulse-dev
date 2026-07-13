# Deployment, Environments & Day-to-Day Operations
> As of 2026-06-18. Part of the PharmaPulse CI Platform Architecture handbook.

## In one paragraph (plain English)
This is the chapter about how the product actually *runs* in the real world — not the code, but the machine it lives on, how a new change gets shipped to clients, and how it stays alive at 2am. The whole platform runs on **one Windows PC that stays powered on**, inside Docker (a way of packaging the app and its database so they run identically every time). That PC is made reachable to clients over the internet through a **Cloudflare Tunnel** (a secure pipe from the PC out to Cloudflare's network — no need to open your home router). There are two copies on that same PC: **Production** (the live one clients use) and **Staging** (a private sandbox to test changes first). Shipping a change means: test it on staging, merge it into the production copy, and rebuild — all driven by a handful of double-clickable PowerShell scripts.

## Why it exists
The business needs the product to be (a) reachable by clients anywhere, with a stable link, (b) safe to change without breaking the live system, and (c) self-healing and backed up so a crash or a bad deploy doesn't lose client data or cause a long outage.

Because this is a young product running on a single PC (not yet a cloud datacenter), the operations layer has to compensate: it adds a watchdog that auto-restarts the app, nightly off-site backups, a "test on staging then promote" workflow, and guardrails that make it *hard* to accidentally wipe production. This chapter is the runbook the founder can hand to the team — and use himself when something is on fire.

## How it works, step by step

### The big picture
```
   Client's browser
        │  (public HTTPS, e.g. https://app.ci-scientists.com)
        ▼
  Cloudflare edge network
        │  (outbound-only "tunnel" — no ports opened on the home router)
        ▼
  ┌─────────────────────────────  YOUR PC (always on)  ─────────────────────────┐
  │  cloudflared  ──▶  http://localhost:8000                                      │
  │                                                                              │
  │  Docker stack  (one project = "pharma_ci" = PRODUCTION)                       │
  │    api ────────── FastAPI; ALSO serves the React web app (one URL, no CORS)  │
  │    celery_worker ─ background jobs (crawling, enrichment, alerts)            │
  │    celery_beat ─── the scheduler that fires those jobs                       │
  │    flower ──────── a dashboard to watch the background jobs                  │
  │    postgres ────── the database (TimescaleDB + pgvector)                     │
  │    redis ───────── the job queue / cache                                     │
  │    minio ───────── file storage (raw HTML, PDFs, screenshots, alert .docx)   │
  │    freshrss ────── the RSS feed reader the crawler pulls from                │
  │    init ────────── runs once at startup to set up/repair the DB, then exits  │
  └──────────────────────────────────────────────────────────────────────────┘
```

The single most important architectural fact: **the API container serves the web app too.** There is no separate frontend deployment (no Vercel, no Netlify). `npm run build` compiles the React app to a `dist/` folder, which is mounted read-only into the API container at `/app/web` (env var `STATIC_DIR=/app/web`). One origin = one URL = no CORS (Cross-Origin Resource Sharing, the browser security rule that bites you when frontend and backend live on different domains). The tunnel only has to point at one thing: `http://localhost:8000`.

### What "Production" and "Staging" really are
- **Production** = the local `main` git branch *in this folder* (`pharmapulse-ci v5\`), run by Docker under the Compose project name `pharma_ci`, exposed via Cloudflare.
- **Staging** = a sibling git **worktree** at `..\pharmapulse-ci-staging` on the `staging` branch, run under the Compose project name `pharmaci_staging`, on offset ports, **local-only (no tunnel)**.
- A **worktree** is a second working folder that shares the same underlying `.git` repository — so the two folders are different checkouts of the same project. Confirm with `git worktree list`.
- **There is NO git remote.** Nothing is pushed to GitHub. "Promote to production" is a *local* `git merge staging → main` plus a Docker rebuild — never a `git push`.

### How a startup actually boots (the init chain)
1. `docker compose up` starts Postgres first and waits until its healthcheck (`pg_isready`) passes.
2. The **`init`** container runs once. It is a long, ordered chain of scripts (see [docker-compose.yml](pharma_ci/docker-compose.yml), lines 54-164):
   - `alembic upgrade head` — applies database migrations (versioned schema changes).
   - `python scripts/reconcile_schema.py` — **the self-heal step.** It looks at the live database and, for every table that already exists, adds any column the code now expects but the table is missing (`ADD COLUMN IF NOT EXISTS`, nullable, additive — never drops or alters data). See [reconcile_schema.py](pharma_ci/scripts/reconcile_schema.py).
   - ~100 more `add_*` / `create_*` / `seed_*` scripts that finish building and populating reference data. They are **idempotent** (safe to re-run; they use `ON CONFLICT DO NOTHING`).
3. Only after `init` **exits successfully** do `api`, `celery_worker`, etc. start (they `depend_on: init: condition: service_completed_successfully`).
4. The launcher script then polls `http://localhost:8000/health` until it returns HTTP 200, and finally ensures the Cloudflare tunnel is up.

> Why `reconcile_schema.py` matters so much: many of the older `add_*`/`seed` scripts load the full code model of a table and assume every column exists. On a *fresh* database that's fine. But on a database that predates a feature, the first query crashes with `column ... does not exist`, `init` exits with an error, and `api`/`celery` never start — **production goes down on a rebuild.** Reconcile runs first and closes that gap. This was added after a real outage.

### The two deploy scripts you must not confuse
| Script | Rebuilds code? | Use it when |
|---|---|---|
| [Start-Public-Server.ps1](Start-Public-Server.ps1) | **YES** — `npm run build` + `docker compose up -d --build` | This is the **real deploy**. New code, frontend changes, a maintenance-window rebuild. |
| [Start-Production.ps1](Start-Production.ps1) | **NO** — `docker compose up -d` only (a no-op if already running) | Just bringing the stack back up (after a reboot). It will **not** pick up new code. |

This is the #1 operational gotcha. `Start-Production.ps1` is the safe "turn it back on" button; it never rebuilds, never recreates live containers, and **never restarts a running tunnel** (so the public URL stays stable). `Start-Public-Server.ps1` is the deliberate rebuild.

### Shipping a change (the promote flow)
The clean way is [Promote-StagingToProduction.ps1](Promote-StagingToProduction.ps1), which does five steps in order:
1. **Saves** any uncommitted work in the staging folder (commits it on the `staging` branch).
2. **Backs up** the production database first (a `.dump` saved next to the repo) — the safety net.
3. **Merges** `staging` into `main` (`git merge staging --no-edit`). On a merge conflict it aborts cleanly with `git merge --abort` — production is left untouched.
4. **Rebuilds** production: `npm run build` + `docker compose build` + `docker compose up -d`.
5. **Health-checks** `:8000`, retrying up to 3 times for transient Docker hiccups, and leaves the tunnel running so the client URL doesn't change.

If it fails, it tells you exactly how to roll back (`git reset --hard HEAD~1` then click the Production icon) and reminds you the DB backup is safe.

## Key components & files

| Component | What it does | Where it lives (file) |
|---|---|---|
| **Start-Public-Server.ps1** | The real production deploy: builds web app, `docker compose up -d --build`, starts/keeps the Cloudflare tunnel. Auto-installs `cloudflared`, generates `AUTH_SECRET_KEY` if missing. | [Start-Public-Server.ps1](Start-Public-Server.ps1) |
| **Start-Production.ps1** | "Turn it back on" — starts Docker Desktop if needed, `docker compose up -d` (NO rebuild), health-checks, leaves a running tunnel alone. Has `-Unattended` for headless autostart. | [Start-Production.ps1](Start-Production.ps1) |
| **Start-Staging.ps1** | Brings up the isolated `pharmaci_staging` stack on offset ports, local-only. **Refuses to run** unless `.env` has `COMPOSE_PROJECT_NAME=pharmaci_staging` (anti-footgun guard). | [Start-Staging.ps1](Start-Staging.ps1) |
| **Start-Team-Server.ps1** | Like Start-Public but exposes over **Tailscale** (a private VPN network) instead of the public internet — for an internal team. | [Start-Team-Server.ps1](Start-Team-Server.ps1) |
| **Promote-StagingToProduction.ps1** | The 5-step promote: save → backup → merge → rebuild → health-check, with rollback instructions. | [Promote-StagingToProduction.ps1](Promote-StagingToProduction.ps1) |
| **Clone-ProdToStaging.ps1** | Copies real production data *into* staging (read-only on prod) so you can reproduce issues against real data. `-IncludeObjects` also mirrors MinIO files. | [Clone-ProdToStaging.ps1](Clone-ProdToStaging.ps1) |
| **Backup-Production.ps1** | Read-only nightly backup: `pg_dump` of the DB + a tar of the MinIO volume, copied **off-machine to OneDrive**. 14-day retention, writes a `backup.log`. | [Backup-Production.ps1](Backup-Production.ps1) |
| **Restore-Production.ps1** | Restores a backup. Defaults to **staging** (rehearsal); restoring into production needs you to type `PRODUCTION` to confirm. Does the TimescaleDB pre/post-restore dance. | [Restore-Production.ps1](Restore-Production.ps1) |
| **Watch-Production.ps1** | One health check; if down, one gentle self-heal (`docker compose up -d`), then emails an alert (and a "recovered" email). De-dupes via a `.watchdog-state` file. Also keeps the quick tunnel alive and emails the URL when it changes. | [Watch-Production.ps1](Watch-Production.ps1) |
| **Setup-Watchdog.ps1** | Registers the Windows Scheduled Task that runs Watch-Production every 5 minutes. | [Setup-Watchdog.ps1](Setup-Watchdog.ps1) |
| **Setup-AutoStart.ps1** | Registers a task that runs `Start-Production.ps1 -Unattended` at logon, so production comes back after a reboot/Windows Update. | [Setup-AutoStart.ps1](Setup-AutoStart.ps1) |
| **Setup-Backups.ps1** | Registers the daily backup task (default **02:30**). | [Setup-Backups.ps1](Setup-Backups.ps1) |
| **Rotate-Secret.ps1** | Swaps a secret (e.g. `OPENAI_API_KEY`) in BOTH prod and staging `.env`, then recreates the services that use it. | [Rotate-Secret.ps1](Rotate-Secret.ps1) |
| **Which-Env.ps1** | Prints a big colored banner: am I in PRODUCTION (red) or STAGING (yellow)? Detected from `COMPOSE_PROJECT_NAME`, git branch, and folder name. | [Which-Env.ps1](Which-Env.ps1) |
| **docker-compose.yml** | Defines all 9 services, the init chain, named volumes, healthchecks, port bindings (all `127.0.0.1`-only), and `restart: unless-stopped`. | [docker-compose.yml](pharma_ci/docker-compose.yml) |
| **pharma_ci/.env** | All secrets and config (gitignored). `AUTH_SECRET_KEY`, `OPENAI_API_KEY`, SMTP creds, `CLOUDFLARE_TUNNEL_TOKEN`, port offsets, `COMPOSE_PROJECT_NAME`. | `pharma_ci/.env` (not in git) |

## Key concepts & terms
- **Docker / container** — a way to package the app + everything it needs so it runs identically anywhere. A "container" is one running piece (the API, the database, etc.).
- **Docker Compose project** — a named group of containers + their network + their data volumes. Production is project `pharma_ci`; staging is `pharmaci_staging`. The name is what keeps them physically separate.
- **Named volume** — Docker's persistent disk storage. `pharma_ci_postgres_data` is the production database's storage; `pharmaci_staging_postgres_data` is a *different* volume. Deleting one never touches the other.
- **Worktree** — a second working folder sharing one `.git` repo. Lets prod (`main`) and staging (`staging`) live side by side.
- **Cloudflare Tunnel / `cloudflared`** — a program that makes an *outbound* connection from the PC to Cloudflare; clients hit a Cloudflare URL and traffic flows back down the tunnel. No router ports opened, home IP hidden.
- **Quick tunnel vs. named tunnel** — quick = a free random `https://<words>.trycloudflare.com` URL that **changes every restart**; named = a stable URL on your own domain (`app.ci-scientists.com`), backed by `CLOUDFLARE_TUNNEL_TOKEN`. Named is production-grade and can run as a 24/7 Windows service.
- **Tailscale** — a private VPN; the alternative exposure path for an internal team (`Start-Team-Server.ps1`).
- **init container** — a one-shot container that prepares the DB (migrate + reconcile + seed) then exits. Everything else waits for it to finish.
- **Alembic** — the database migration tool (versioned, ordered schema changes).
- **TimescaleDB / pgvector** — Postgres add-ons: TimescaleDB for time-series tables, pgvector for the AI similarity-search embeddings. The DB image (`timescale/timescaledb-ha:pg16`) bundles both.
- **Celery / Beat / Flower** — Celery runs background jobs; Beat is the cron-like scheduler that fires them; Flower is a web dashboard to watch them.
- **MinIO** — an S3-compatible file store (raw HTML, PDFs, screenshots, generated `.docx` alerts).
- **Self-heal** — when the watchdog finds the app down, it runs `docker compose up -d` once — the same safe reconcile that recovered a real outage — before alerting.

## How it connects to the rest of the platform
- **Feeds & ingestion** (FreshRSS + Celery): the crawler reads from the FreshRSS container; Celery Beat schedules crawl/filter/enrich jobs. This ops layer is what keeps those workers alive and restarts them.
- **Database & schema**: the init chain (Alembic + reconcile + the `create_*`/`add_*` scripts) is the bridge between the *code's* expectation of the schema and the *live* database. Every chapter that adds a table/column adds a script here.
- **The web app / API**: there is no separate frontend deploy — the API container serves `dist/`. So "deploying the frontend" is just `npm run build` + a container recreate inside this ops flow.
- **AI / LLM layer**: keys (`OPENAI_API_KEY`, `ANTHROPIC_API_KEY`) live only in `pharma_ci/.env` on the server, never in the browser bundle. `Rotate-Secret.ps1` is how those get changed.
- **Auth & accounts**: `AUTH_SECRET_KEY` signs login tokens; it's generated by the launchers. Rotating it signs everyone out. The init step seeds the first admin from `ADMIN_EMAIL`/`ADMIN_PASSWORD`.
- **Monitoring/alerts**: the watchdog uses the same Gmail SMTP creds in `.env` that the alert-delivery subsystem uses.

## Current state, gotchas & risks

### Solid
- **Isolation is real.** Staging and production share *nothing* at runtime — different Docker projects, networks, volumes, ports. `Start-Staging.ps1` literally refuses to run unless `.env` says `COMPOSE_PROJECT_NAME=pharmaci_staging`.
- **Self-healing startup.** `reconcile_schema.py` running before the seed chain prevents the classic "rebuild downs prod with `column does not exist`" failure.
- **Layered safety on promote.** A DB backup is taken *before* every promote; merge conflicts abort without touching prod; health-check retries 3×.
- **Off-site backups.** DB + MinIO copied nightly to OneDrive, so a copy lives off the machine. 14-day retention.

### Fragile / known edge-cases
- **It runs on one home PC.** That PC must stay on, awake, and online. Cloudflare's edge is reliable; the PC and home internet are the weak link. The honest next step (per [DOCS/PUBLIC_ACCESS.md](DOCS/PUBLIC_ACCESS.md)) is a ~$5/mo cloud VPS running the same Docker stack + same named tunnel.
- **`Start-Production.ps1` does NOT rebuild.** If someone uses it expecting new code to appear, it won't — they need `Start-Public-Server.ps1` (or the promote script).
- **Quick-tunnel URL is ephemeral.** It changes on every restart/reboot. The watchdog emails the new URL when it changes, but the real fix is the **named tunnel** for `ci-scientists.com` (token is in `Cloudflare.txt`; install once as a Windows service for a permanent URL that survives reboot). Per the migration memory note, a stale/dead tunnel URL was an issue after the laptop copy — verify the named tunnel service is actually installed and running.
- **`core.autocrlf=true`** on this repo makes `git status` show **~120 phantom "modified" files** (line-ending churn only, no real change). Use `git diff --ignore-cr-at-eol` to see *real* changes. Don't be alarmed by the noise; don't blindly `git add -A` thinking the tree changed.
- **The tunnel must NOT be restarted during a deploy.** All the launchers are written to *leave a running tunnel alone* so the URL stays stable — preserve that behavior in any new script.
- **`docker compose down -v` is the nuclear button.** The `-v` flag deletes the named volumes — i.e. the database and all files. Plain `down`/`up`/`restart` never touch volume data. **Never run `down -v` (or `docker volume rm`) in the production folder.**
- **Watchdog blind spot.** It runs *on the PC*, so it cannot alert if the whole PC, Docker, or the internet is down (it isn't running then). An external monitor (UptimeRobot on the named-tunnel `/health` URL) covers that — but only once the URL is stable.
- **Postgres has no host port.** To inspect the DB you must go through the container: `docker compose exec postgres psql -U postgres pharma_ci`. This is deliberate (keeps the DB private).
- **The init chain is ~110 scripts long.** It's idempotent and ordered, but it's a lot of surface area. Any new migration must be reviewed for destructive ops (`DROP`, `ALTER ... DROP COLUMN`) before a prod rebuild, because it runs against real client data.

### Half-built / aspirational
- **2FA (two-factor auth) is not enabled yet.** Login is rate-limited (HTTP 429 on brute force) but a second factor is still a to-do (Cloudflare Access or app TOTP). See [DOCS/SECURITY.md](DOCS/SECURITY.md).
- **`WEB_ORIGINS` (CORS lock) is currently open.** Should be set to the named-tunnel origin once that URL is permanent.
- **Some pipeline stages use heuristic stand-ins, not real LLM calls** ([pharma_ci/RUN.md](pharma_ci/RUN.md)) — an ingestion concern, but worth knowing the system isn't fully "AI everywhere" yet.

## What to know for the tech meeting
- **"Production is a single Windows PC running Docker, exposed by a Cloudflare Tunnel; there is no git remote and no separate frontend host."** This is the most surprising fact for an engineer used to cloud CI/CD — own it up front.
- **"Promote = merge staging→main locally + a full Docker rebuild, not a push."** Driven by `Promote-StagingToProduction.ps1`, which backs up the DB first.
- **"`Start-Production.ps1` brings it back up but does NOT rebuild; `Start-Public-Server.ps1` is the real deploy."** Be precise about which is which.
- **"The init container self-heals the schema (`reconcile_schema.py`) before seeding, which is what stops a rebuild from downing prod with `column does not exist`."** This shows the system learned from a real outage.
- **"Backups are nightly, off-site to OneDrive (DB + MinIO), 14-day retention; restores rehearse into staging by default."** A backup you've never restored is only a hope — restore rehearsal is built in.
- **"A 5-minute watchdog auto-restarts and emails on failure, but it can't see a dead PC/internet — that's why a named tunnel + external uptime monitor is the planned hardening."** Honest about the blind spot.
- **Likely question: "Why a home PC and not the cloud?"** — Cost and simplicity to start; the documented migration path is a $5/mo VPS running the identical stack + the same named tunnel.
- **Likely question: "What about that huge `git status`?"** — `core.autocrlf=true` line-ending noise; use `git diff --ignore-cr-at-eol`. Not real changes.
- **Likely question: "How is staging prevented from touching prod data?"** — Separate Docker project/volumes + a hard guard in `Start-Staging.ps1` that refuses to run against a non-staging `.env`.
- **Likely question: "Single point of failure?"** — Yes, one PC. Mitigations: `restart: unless-stopped`, autostart-at-logon task, watchdog, off-site backups. Real fix: move to a VPS. Be ready to discuss this honestly.

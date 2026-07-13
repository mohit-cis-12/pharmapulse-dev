# System Architecture & Runtime Topology
> As of 2026-06-18. Part of the PharmaPulse CI Platform Architecture handbook.

## In one paragraph (plain English)
PharmaPulse is not a single program — it is a small fleet of cooperating programs (we call them
"services" or "containers") that run side by side on one machine. Some of them serve the screens the
team looks at, some of them quietly do background work around the clock (scraping news, calling AI to
read it, building alerts), and some of them are plumbing the others depend on (a database to remember
everything, a message queue to hand jobs around, file storage for documents). This chapter is the map:
it names every running piece, says what each one is for, and shows how a click in the browser and an
overnight background job each travel through the system.

## Why it exists
A competitive-intelligence (CI) platform has two very different workloads happening at once. One is
**interactive**: an analyst opens the app and expects an instant answer — show me today's brief, run
this skill, search the corpus. The other is **continuous and heavy**: every 20-30 minutes the system
must fetch ~1,000 sources, filter them, call AI models to read them, and assemble alerts — work that
can take minutes per item and must not freeze the screens. The only sane way to do both is to split
the system into separate processes, each tuned for its job, talking over well-defined channels. That
split is exactly what this chapter documents. It also means a crash in the background crawler never
takes down the website, and we can scale the slow parts independently of the fast parts.

## How it works, step by step

Everything is defined in [docker-compose.yml](pharma_ci/docker-compose.yml), which is the single
"recipe" that starts all nine services. Docker Compose is just a tool that reads that one file and
launches each service in its own isolated box (a "container") on a shared private network, so they can
find each other by name (e.g. the API reaches the database simply by calling the host `postgres`).

### The nine services, grouped

```
                          ┌─────────────────────────────────────────────┐
   BROWSER / ELECTRON     │            DOCKER COMPOSE STACK              │
   ────────────────       │                                             │
        │                 │   ┌─────────┐        ┌──────────────┐       │
        │  HTTPS           │   │  init   │ once   │  freshrss    │ RSS   │
        │ (via Tailscale)  │   │ (boot   │──────► │  (feed       │◄──────┼── publishers
        ▼                  │   │  DB,    │        │  aggregator) │       │   (FierceBiotech,
   ┌─────────┐  serves SPA │   │  exits) │        └──────┬───────┘       │    FDA, Endpoints…)
   │   api   │◄────────────┼─►          ▲                │ greader API   │
   │(FastAPI │             │            │ schema ready   ▼               │
   │ +static)│──┐          │   ┌────────┴──────┐   ┌─────────────┐       │
   └────┬────┘  │ enqueue  │   │   postgres    │   │celery_worker│──────►│ scrape /
        │       │ jobs     │   │ (TimescaleDB  │◄──│ (crawl,     │       │ LLM APIs
        │       ▼          │   │  + pgvector)  │   │  filter,    │◄──────┘
        │   ┌───────┐      │   └───────────────┘   │  enrich)    │
        │   │ redis │◄─────┼──────────┐   ▲        └──────┬──────┘
        │   │(broker│      │          │   │ results       │ reads/writes
        │   │ +cache│◄─────┼──────────┼───┼───────────────┤
        │   └───┬───┘      │          │   │               ▼
        │       │ schedule │   ┌──────┴───┐         ┌───────────┐
        │       └──────────┼──►│celery_beat│        │   minio   │
        │                  │   │(clock)    │        │ (S3 files:│
        │  reads/writes    │   └───────────┘        │  PDFs,    │
        └──────────────────┼─────────────────────► │  docx,    │
                           │   ┌────────┐           │  screens) │
                           │   │ flower │ (Celery   └───────────┘
                           │   │  UI)   │  monitor)             │
                           │   └────────┘                       │
                           └─────────────────────────────────────┘
```

**Infrastructure (the plumbing):**
1. **`postgres`** — the system's long-term memory. A PostgreSQL database, but a special build
   (`timescale/timescaledb-ha:pg16`) that bundles two extensions the app needs: **TimescaleDB**
   (makes huge time-stamped tables fast) and **pgvector** (lets the database store and search the
   numeric "fingerprints" of articles for AI semantic search). It deliberately publishes **no host
   port** — only the other containers can reach it, which keeps the data private.
2. **`redis`** — a fast in-memory store doing double duty: it is the **Celery broker** (the message
   queue that hands background jobs from the schedulers to the workers) and a general-purpose
   **cache** (e.g. the 30-day Google-News URL decoder cache mentioned in the scheduler).
3. **`minio`** — S3-compatible object storage. S3 (Simple Storage Service) is Amazon's file-storage
   standard; MinIO is a self-hosted clone of it. This is where big files live: raw scraped HTML, PDFs,
   page screenshots, and the branded `.docx` alert documents. Buckets are named in
   [config.py](pharma_ci/app/config.py) (`pharma-ci-raw`, `pharma-ci-pdfs`, `pharma-ci-screenshots`,
   `pharma-ci-alerts`).
4. **`freshrss`** — a self-hosted RSS reader (off-the-shelf, `freshrss/freshrss:latest`). It quietly
   polls publisher feeds (FierceBiotech, Endpoints, FDA, ClinicalTrials.gov…) **twice an hour on its
   own internal cron** (`CRON_MIN: "3,33"`). Our workers then read FreshRSS through its Google Reader
   API at `/api/greader.php`. Think of it as our own private, always-fresh inbox of industry headlines.

**The one-shot bootstrapper:**
5. **`init`** — runs once at startup, does the database setup, then exits. See "the init chain" below.

**The application:**
6. **`api`** — the FastAPI (a Python web-API framework) backend. This is the brain that the screens
   talk to: it answers every HTTP request from the browser and **also serves the website itself** (the
   built React app) when `STATIC_DIR` is set, so the whole product lives at one URL. Defined in
   [main.py](pharma_ci/app/main.py).
7. **`celery_worker`** — the muscle. A pool of background workers (Celery is Python's standard
   background-job system) that actually do the slow work: scraping, keyword filtering, AI enrichment,
   dispatching alerts. Started with `--concurrency=8` across six job lanes (queues).
8. **`celery_beat`** — the clock. Celery Beat reads a schedule and drops jobs onto the queue at the
   right times (e.g. "pull publisher feeds every 20 min", "sync the trial landscape daily at 04:40
   UTC"). It does no work itself — it just rings the bell; the workers answer.
9. **`flower`** — a small web dashboard (on port 5555) for watching Celery: which jobs ran, which
   failed, how long they took. Monitoring only — it controls nothing.

### Flow A — a browser request (interactive)
1. The analyst opens the app. In the team deployment the URL is reached through **Tailscale** (a
   private VPN-like mesh network); `tailscale serve` forwards it to `http://localhost:8000`, the `api`
   container. The owner can instead use the **Electron desktop app**, which loads the same UI.
2. The browser loads the React single-page app (SPA) — static files (`index.html`, JS/CSS) served by
   the `api` container straight from the built `dist/` folder (the `serve_spa` catch-all in
   [main.py](pharma_ci/app/main.py)).
3. The page makes API calls (e.g. `GET /brief`, `POST /generate`). The frontend figures out the
   backend address in [api.ts](src/pipeline/api.ts) `defaultApiBase()` — same origin in production, or
   `http://localhost:8000` for dev/Electron — and attaches the user's login token as an
   `Authorization: Bearer` header.
4. FastAPI matches the path to one of ~70 **routers** (grouped sub-APIs), runs the handler, which opens
   a database session via `get_db()` in [database.py](pharma_ci/app/database.py), reads/writes
   `postgres`, possibly fetches a file from `minio`, and returns JSON.
5. The browser renders the result. No AI API keys ever touch the browser — every LLM call is made
   server-side (noted explicitly in [vite.config.ts](vite.config.ts)).

### Flow B — a background job (continuous)
1. `celery_beat` reaches a scheduled time (defined in
   [celery_app.py](pharma_ci/workers/celery_app.py)) — say every 20 minutes for publisher feeds — and
   pushes a task message onto a **Redis** queue.
2. A free `celery_worker` process picks the message off its queue. Each task family is routed to a
   dedicated lane: `crawl` (scraping), `crawl_low` (rate-capped overflow), `filter` (keyword passes),
   `enrich` (LLM calls), `dispatch` (the registry tick), `ctgov` (polite ClinicalTrials.gov sync).
3. The worker does the work — e.g. reads FreshRSS via the Google Reader API, scrapes full text, runs
   the keyword gate, calls an AI model to judge relevance, writes the resulting article to `postgres`,
   stashes raw HTML/PDFs/screenshots in `minio`.
4. When done it acks (acknowledges) the message. Tasks ack **late** (`task_acks_late=True`) and
   re-queue if the worker dies, so a crash never silently drops a job; results expire from Redis after
   24 hours.
5. The next time the analyst loads the brief (Flow A), the freshly-written rows are simply there.

### The `init` chain (one-time DB bootstrap)
`init` runs **before** `api` and `celery_worker` are allowed to start (they `depends_on` it
"completed_successfully"). It runs `alembic upgrade head` (applies the versioned schema migration that
creates every table, enables the `vector` and `timescaledb` extensions, and converts `articles`,
`raw_documents`, and `source_crawl_runs` into TimescaleDB **hypertables**), then runs **~120 sequential
seed/patch scripts** (visible in [docker-compose.yml](pharma_ci/docker-compose.yml) lines 56-164) that
add columns, create newer tables, and seed reference data (ontology, keyword rules, therapy areas,
bookmarks, feature flags…). Every one of these is **idempotent** (`ON CONFLICT DO NOTHING`, `IF NOT
EXISTS`), so it is safe for `init` to re-run on every `docker compose up` — it simply no-ops on
anything already done, then exits.

## Key components & files

| Component | What it does | Where it lives (file) |
|---|---|---|
| Compose stack definition | The recipe that starts all 9 services, the network, volumes, healthchecks, and the init chain | [docker-compose.yml](pharma_ci/docker-compose.yml) |
| Backend image build | Builds the one Python image shared by `api`, `init`, worker, beat, flower; installs all Python deps + the stealth browser | [Dockerfile](pharma_ci/Dockerfile) |
| FastAPI app + router map | App entrypoint; CORS; mounts ~70 routers; serves the SPA from `STATIC_DIR`; fails fast if `AUTH_SECRET_KEY` is unset | [main.py](pharma_ci/app/main.py) |
| Config (env contract) | Typed view over all environment variables — DB/Redis/S3 URLs, LLM keys, feature flags, auth secret | [config.py](pharma_ci/app/config.py) |
| DB engine & sessions | SQLAlchemy 2.0 engine (pool of 10, +20 overflow, `pool_pre_ping`), `SessionLocal`, `get_db()` dependency | [database.py](pharma_ci/app/database.py) |
| Schema migration | Creates all tables, enables `vector` + `timescaledb`, builds the 3 hypertables + the HNSW vector index | [0001_initial_schema.py](pharma_ci/alembic/versions/0001_initial_schema.py) |
| Celery app (queues + clock) | Defines the 6 queues, task routing, retry policy, and the entire Beat schedule | [celery_app.py](pharma_ci/workers/celery_app.py) |
| Worker task families | The actual background jobs (crawl, fetch, enrich, intelligence, monitors, alert rules, health…) | [pharma_ci/workers/](pharma_ci/workers/) |
| Health endpoint | `GET /health` live-pings Postgres, Redis and MinIO on every call | [health.py](pharma_ci/app/api/health.py) |
| React app shell | The single-page app: top nav + 8 "modes" (Brief, News, Summarize, Competitors, Intelligence, Agent, Workflow, Admin/Pipeline) with RBAC gating | [App.tsx](src/App.tsx) |
| React entry / auth wrap | Mounts React, wraps the app in `AuthProvider` + `AuthGate` (login wall) | [main.tsx](src/main.tsx) |
| Frontend API base resolver | Decides which backend URL to call (same-origin vs localhost), attaches the bearer token, retries | [api.ts](src/pipeline/api.ts) |
| Local persistence (desktop) | In Electron, history/templates/backgrounds save to a local SQLite DB; in a plain browser, to localStorage | [db.ts](src/services/db.ts), [database.cjs](database.cjs) |
| Electron desktop wrapper | Packages the SPA as a Windows desktop app; wires IPC handlers to the local SQLite store | [electron-main.cjs](electron-main.cjs) |
| Vite build config | Bundles the React app; excludes `electron` from the web bundle; HMR for dev | [vite.config.ts](vite.config.ts) |
| Frontend manifest | npm scripts (`dev`, `build`, `build:windows`), deps, electron-builder config | [package.json](package.json) |

## Key concepts & terms
- **Container / service** — one program running in its own isolated box. Nine of them make up
  PharmaPulse. "Service" is the name in the compose file; "container" is the running instance.
- **Docker Compose** — the tool that reads one YAML file and starts/stops the whole fleet together.
- **FastAPI** — the Python framework for the backend web API. Async, fast, auto-generates `/docs`.
- **Router** — a sub-API grouping related endpoints (e.g. `feed`, `alerts`, `auth`). The app has ~70.
- **SPA (single-page application)** — a website that loads once then updates in place via JS; ours is
  built with **React** and bundled by **Vite**.
- **Electron** — a way to wrap a web app as an installable desktop program (Chromium + Node.js).
- **Celery** — Python's background-job system. **Worker** = does jobs; **Beat** = the scheduler clock;
  **broker** = the queue (here Redis) that connects them; **Flower** = the monitoring UI.
- **Queue / concurrency** — jobs are sorted into lanes (`crawl`, `enrich`, …); concurrency is how many
  run at once in a lane (set at launch, not in code — e.g. `enrich`=4 to respect LLM API quotas).
- **PostgreSQL** — the relational database (system of record).
- **TimescaleDB** — a Postgres extension that auto-partitions time-stamped tables ("hypertables") so
  they stay fast as they grow huge.
- **Hypertable** — a Postgres table TimescaleDB has chopped into time-based chunks under the hood.
  Three exist: `articles`, `raw_documents`, `source_crawl_runs` (plus `llm_usage`, converted later).
- **pgvector / HNSW** — pgvector lets Postgres store AI "embeddings" (numeric fingerprints of text);
  HNSW is the index type that makes "find the most similar articles" fast.
- **Embedding** — a list of numbers representing a piece of text's meaning, used for semantic search.
- **MinIO / S3 / bucket** — self-hosted file storage; S3 is the de-facto API; a "bucket" is a folder.
- **FreshRSS / Google Reader API** — our self-hosted RSS aggregator, read by workers via its
  `/api/greader.php` endpoint.
- **Migration (Alembic)** — a versioned, repeatable script that builds/changes the DB schema.
- **CORS** — the browser security rule controlling which web origins may call the API.
- **JWT (JSON Web Token)** — the signed login token the browser sends on every request.
- **Tailscale** — the private mesh network the team uses to reach the app securely off one machine.

## How it connects to the rest of the platform
This chapter is the skeleton every other chapter hangs on:

- **Feeds & Ingestion** (`celery_worker` on the `crawl`/`filter` queues, fed by `freshrss` and the
  Beat schedule) → writes articles into `postgres`. Covered in the Data Ingestion chapter.
- **AI Enrichment & Skills** (the `enrich` queue + the `/generate` API + `app/skills`) → reads
  articles, calls LLMs (OpenAI / Anthropic / DeepSeek / Gemini / local Ollama, all configured in
  [config.py](pharma_ci/app/config.py)), writes summaries/alerts, and stores `.docx` files in `minio`.
- **Intelligence layer** (landscape sync, catalysts, signals, trial-change detection, forecasting) —
  Beat tasks on the `ctgov` queue that enrich `postgres` and feed the Intelligence and Brief screens.
- **Alerting & Delivery** (`alert_rules`, `monitors`, digests) — Beat sweeps that turn events into
  review-queue alerts, delivered out via SMTP email / Slack webhook (config in `config.py`).
- **Auth & RBAC** — `AuthGate` + `AuthProvider` on the frontend, the `auth` router + JWT on the
  backend; every router sits behind it. The 8 frontend "modes" in [App.tsx](src/App.tsx) are gated per
  permission.
- **Frontend surfaces** — every screen (Morning Brief, News, Summarize, Competitors, Intelligence,
  Agent, Workflows, Pipeline console) is one mode in the single React shell, all talking to the same
  `api` service.

## Current state, gotchas & risks
- **Single-machine deployment.** The whole stack runs on one host via Docker Compose — there is no
  Kubernetes, no multi-node clustering, no load balancer. That's appropriate for the current team size
  but is the hard scaling ceiling: vertical (bigger machine) only, until re-architected.
- **`api` runs 2 uvicorn workers, not `--reload`.** A comment in
  [docker-compose.yml](pharma_ci/docker-compose.yml) explains: a single `--reload` worker dropped idle
  keep-alive connections, so the browser saw `ERR_EMPTY_RESPONSE` / "Cannot reach the server." Two
  workers + a 30s keep-alive timeout fixed it. **Consequence: backend code changes need a container
  rebuild, not a hot reload** — the app is COPY'd into the image.
- **`/dev/shm` must be enlarged.** Both `api` and `celery_worker` set `shm_size: "1gb"` because the
  stealth Chromium browser crashes on Docker's default 64 MB shared-memory segment. Forget this on a
  new host and full-text/stealth scraping silently breaks.
- **`AUTH_SECRET_KEY` is a hard startup gate.** [main.py](pharma_ci/app/main.py) raises `RuntimeError`
  and the API refuses to boot if it is blank — so tokens can never be forged with an empty key. (The
  worker/beat/init containers don't import main.py, so they start regardless.)
- **CORS opens to `*` if `WEB_ORIGINS` is blank.** Fine for single-machine use; for the Tailscale
  deployment `WEB_ORIGINS` should be set to lock it down (see the comment in
  [config.py](pharma_ci/app/config.py)).
- **FreshRSS needs a manual first-run setup.** It is not auto-provisioned: someone must open
  `http://localhost:8081`, run the install wizard, create a user, generate an API password, and import
  `config/publisher_feeds.opml`. Until then, publisher discovery is dead. (See the long comment on the
  `freshrss` service.)
- **Feature flags read once per process.** Many behaviors (e.g. `ingest_nm_enabled`,
  `use_feed_dispatchers`, `config_template_enabled`) are read at process start because `get_settings()`
  is `@lru_cache`'d. **Flipping a flag requires restarting the worker and/or beat to take effect** —
  the Beat schedule in particular is built at import time.
- **`init` is a long serial chain.** ~120 scripts run one after another; if one is non-idempotent or
  fails, `init` exits non-zero and `api`/`worker` won't start (they wait on
  `service_completed_successfully`). It is the single most fragile part of a fresh boot. The whole
  schema's history lives in compose, not purely in Alembic.
- **Two separate "databases."** The server-side PostgreSQL is the real system of record. But the
  desktop/browser app ALSO has a tiny **local** store ([db.ts](src/services/db.ts) → SQLite in
  Electron, localStorage in a plain browser) holding the analyst's personal Summarize history,
  templates, and drug backgrounds. These are not the same data — a common point of confusion.
- **The DB has no published host port** — to inspect it you must
  `docker compose exec postgres psql -U postgres pharma_ci`. Intentional, but trips people up.

## What to know for the tech meeting
- **"We run nine cooperating services on one machine, orchestrated by Docker Compose."** Name the
  three groups: plumbing (postgres, redis, minio, freshrss), the app (api), and the background fleet
  (celery_worker, celery_beat, flower) plus the one-shot init.
- **"Interactive and background work are separated on purpose."** The website (FastAPI) stays snappy
  because the heavy scraping/AI work runs in Celery workers off a Redis queue — a crash in one doesn't
  take down the other.
- **"One URL serves both the API and the website."** FastAPI serves the built React SPA from
  `STATIC_DIR`, so the team hits a single Tailscale address; the owner can also use the Electron
  desktop build.
- **"Postgres does triple duty."** Relational data + TimescaleDB hypertables for the high-volume
  time-series tables (`articles`, `raw_documents`, `source_crawl_runs`, `llm_usage`) + pgvector for
  semantic search. Likely question: *"Why TimescaleDB-HA and not plain pgvector?"* — because the image
  must bundle BOTH extensions; the plain pgvector image lacks timescaledb the migration requires.
- **"Redis is both the job queue and a cache."** Broker on DB 1, results on DB 2, cache on DB 0.
- **"There are six Celery queues with different concurrencies"** — e.g. `enrich`=4 to respect LLM API
  rate limits, `crawl_low`=2 to avoid being blocked by publishers. Tuned at launch, not in code.
- **"The schedule is all in `celery_app.py`."** Be ready for: *"What's the freshness cadence?"* —
  publisher feeds every 20 min, Google News every 2 h, listing-source crawl every 30 min, intelligence
  syncs nightly (04:40-06:10 UTC), alert sweeps hourly, digest flush 07:00 UTC.
- **Likely question: *"How do you deploy a backend change?"*** — Rebuild the image and restart; there
  is no hot-reload in the staging/prod containers. (Promote = merge staging→main + rebuild.)
- **Likely question: *"What happens on first boot / a fresh machine?"*** — The `init` container runs
  Alembic + ~120 idempotent seed scripts, then exits; only then do `api`/`worker` start. FreshRSS still
  needs a one-time manual wizard.
- **Honest risk to raise yourself:** *"We're single-host today — scaling is vertical until we cluster,
  and the init chain plus the once-per-process feature flags are the boot-time fragilities we watch."*

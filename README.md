# PharmaPulse CI

**An automated competitive-intelligence platform for the pharmaceutical industry.**
(Application brand: *CI Scientists*.)

PharmaPulse CI is an always-on AI analyst. It watches **~1,000 news sources** and the major
clinical-trial / regulatory registries for a given disease area, reads every new item with an LLM,
throws away the noise, collapses duplicate retellings of the same story, scores what's left by how much
it actually matters, and delivers it three ways — a ranked **news feed**, a **morning brief** ("what
changed since you last logged in"), and **human-reviewed real-time alerts** (email / Slack). On top of
the raw news it tracks **clinical-trial changes**, maintains a calendar of market-moving **catalysts**,
and **forecasts** probability of success.

> 📖 **Full architecture handbook:** [`DOCS/Platform-Architecture/`](DOCS/Platform-Architecture/README.md)
> — start with [00 — Executive Overview](DOCS/Platform-Architecture/00-executive-overview.md).

---

## What it does

- **Ingests ~1,000 sources** three ways — self-hosted RSS (FreshRSS), Google News keyword queries, and a
  polite anti-bot **stealth crawl** of feed-less pages — plus official APIs (ClinicalTrials.gov, openFDA,
  PubMed, SEC).
- **AI relevance + enrichment** — a low-cost "collation" model decides if each article is on-topic and
  writes a structured summary (headline, key facts, event type, companies/drugs, "so what").
- **Semantic dedup** — embeddings collapse the same story told by five outlets into one item.
- **Scoring** — every item gets a priority band (High/Med/Low) and a 0–100 materiality score.
- **Human-in-the-loop alerts** — nothing is auto-sent; a reviewer approves before email/Slack delivery.
- **Intelligence layer** — clinical-trial change tracking, a catalysts/events calendar, a "what changed"
  signal stream, a knowledge graph, and an outcome-forecasting engine that labels modeled vs. estimated.
- **No-code onboarding** — tracked diseases are data; an admin wizard adds a new indication in minutes.

## Architecture at a glance

A fleet of cooperating services on one machine, split into interactive vs. background work:

```
 sources (RSS / stealth crawl / official APIs)
        │
        ▼
 [1] Ingestion & scraping  (Celery workers)  → fetch-time gates, full text, true publish date
        ▼
 [2] Filtering + AI relevance                 → keyword gate → LLM relevance → summary → semantic dedup
        ▼
 [3] PostgreSQL (TimescaleDB + pgvector)  ◄──►  [4] Intelligence: trials · catalysts · signals · forecast
        ▼
 [5] Delivery: News feed · Morning Brief · Alerts → human review → Email/Slack · Chat/RAG · .docx skills

 Infra: FastAPI (API + serves the React UI) · Postgres · Redis · Celery worker+beat · MinIO (S3) · FreshRSS
 Public access: Cloudflare Tunnel
```

## Tech stack

| Layer | Technology |
|---|---|
| Frontend | React 19 + Vite + TypeScript + Tailwind (optional Electron desktop build) |
| Backend API | FastAPI (Python) — also serves the built frontend at one URL |
| Background work | Celery (worker + beat scheduler) over Redis |
| Database | PostgreSQL + TimescaleDB + pgvector (~80 tables); Alembic migrations |
| Storage / cache | MinIO (S3-compatible) · Redis |
| Ingestion | FreshRSS · Scrapling / stealth Chromium · trafilatura / newspaper3k |
| LLM providers | OpenAI · Anthropic (Claude) · Google Gemini · DeepSeek · local Ollama (swappable per profile) |
| Runtime / access | Docker Compose · Cloudflare Tunnel |

## Repository layout

| Path | What's there |
|---|---|
| `src/` | React + Vite frontend (TypeScript) |
| `pharma_ci/` | FastAPI backend, Celery workers, crawler, Alembic migrations, `docker-compose.yml` |
| `DOCS/` | Architecture handbook (`Platform-Architecture/`) + ops docs |
| `tests/` | End-to-end test scripts (standalone Node, see below) |
| `skills/`, `cloud-skills/` | House-style document generators & agent skills |
| `*.ps1` | Windows operations scripts (start / staging / promote / backup / watchdog) |

## Running locally

### 1. Backend (Docker)

```bash
cd pharma_ci
cp .env.example .env        # then fill in real values (see Configuration)
docker compose up --build
```

The init container seeds the database schema and the first admin account on first run. The API (and the
UI it serves) comes up at <http://localhost:8000>.

### 2. Frontend (Vite dev server)

```bash
npm install
npm run dev                 # http://localhost:3000, talks to the backend API
```

Other scripts: `npm run build` (production bundle), `npm run lint` (type-check),
`npm run electron:start` (run the same UI as a desktop app).

## Configuration

All secrets live in **`pharma_ci/.env`** — see [`pharma_ci/.env.example`](pharma_ci/.env.example) for
every variable (LLM keys, SMTP, `AUTH_SECRET_KEY`, admin bootstrap, Cloudflare tunnel token, etc.).
The repo ships **only `.example` templates**; real `.env` files and any credential files are gitignored
and must never be committed.

## Tests

The `tests/` suite is **standalone Node scripts** (not the Playwright test runner). They drive a running
instance through the UI/API and read credentials from environment variables:

```bash
EMAIL=admin@example.com PASS=change-me BASE=http://localhost:8001 node tests/brief-test.mjs
node tests/run-all.mjs      # runs the full suite
```

## Deployment & operations

Runs on a single always-on Windows PC inside Docker, with two isolated stacks — **production** (Docker
project `pharma_ci`, exposed via Cloudflare Tunnel) and **staging** (`pharmaci_staging`, local-only).
Shipping a change = test on staging, then promote (local `git merge staging → main` + full rebuild) via
`Promote-StagingToProduction.ps1`. Details:
[12 — Deployment, Environments & Operations](DOCS/Platform-Architecture/12-deployment-environments-and-operations.md).

---

*Private / proprietary. © CI Scientists.*

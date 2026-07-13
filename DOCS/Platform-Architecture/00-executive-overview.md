# 00 — Executive Overview & How It All Fits Together
> As of 2026-06-18. Part of the PharmaPulse CI Platform Architecture handbook.

This is the opening chapter of the handbook. Read it first. It gives you the whole platform in one
sitting — what it does, how a single piece of news travels through it end to end, what every major
part is for, and what to say (and expect to be asked) in the engineering meeting. Every later chapter
zooms into one subsystem; this one is the map that holds them all together.

---

## What PharmaPulse CI is, in one paragraph

PharmaPulse CI is an **automated competitive-intelligence service for the pharmaceutical industry**.
"Competitive intelligence" (**CI**) means keeping watch on what rival drug companies, regulators, and
clinical trials are doing in a specific disease area. Today, a pharma analyst does this by hand —
reading hundreds of press releases, regulator notices, trial-registry updates, and trade-news stories
every day, trying not to miss the one announcement that matters. PharmaPulse does that watching
automatically, around the clock, across roughly **1,000 sources**. It reads each new item with AI,
throws away the noise, removes duplicate retellings of the same story, scores what's left by how much
it actually matters, and then presents it three ways: a clean **news feed** per disease, a **morning
brief** ("here's what changed since you last logged in"), and **alerts** that a human reviews before
they go out by email or Slack. On top of the raw news, it tracks **clinical trials** as they change,
builds a calendar of **upcoming events** that can move a drug program (an FDA decision, a trial
readout), and even **forecasts** how likely a drug is to succeed. In short: it turns the firehose of
pharma news and trial data into a short, ranked, decision-ready briefing.

## The one-sentence pitch

**PharmaPulse CI is an always-on AI analyst that watches ~1,000 pharma sources and clinical-trial
registries for a disease, filters the noise, and delivers a ranked daily brief, real-time alerts, and
forward-looking trial and forecast intelligence — so a CI team sees what matters today instead of
finding out next week.**

---

## The big picture (architecture at a glance)

The platform is not one program — it is a small **fleet of cooperating programs** ("services") running
side by side on a single machine, coordinated by Docker (a tool that packages each program in its own
isolated box so they always run identically). Some serve the screens; some quietly do heavy work in the
background; some are shared plumbing the others depend on.

```
                          THE OPEN INTERNET
   publishers (FierceBiotech, Endpoints, STAT, FDA, EMA, PR wires…)
   company press/newsroom pages (~1,000)   ClinicalTrials.gov / openFDA / PubMed / SEC
            │                       │                        │
            ▼ (RSS)                 ▼ (stealth crawl)         ▼ (official APIs)
   ┌────────────────────────────────────────────────────────────────────────┐
   │  [1] INGESTION & SCRAPING   (Celery background workers)                  │
   │     FreshRSS feeds + Google News queries + stealth listing crawl        │
   │     → fetch-time gates (dedup, allow/block, keyword GATE, recency)      │
   │     → grab full article text, verify the true publish date              │
   └────────────────────────────────────────────────────────────────────────┘
            │  raw article (status = processing)
            ▼
   ┌────────────────────────────────────────────────────────────────────────┐
   │  [2] FILTERING + AI RELEVANCE   (the "collation" AI profile)            │
   │     cheap keyword sieve → AI "is this relevant?" → write AI summary     │
   │     → semantic dedup (collapse the same story told 5 ways)              │
   └────────────────────────────────────────────────────────────────────────┘
            │  enriched, deduped, scored article
            ▼
   ┌──────────────────────────┐        ┌───────────────────────────────────┐
   │  [3] DATABASE            │◄──────►│  [4] INTELLIGENCE LAYER            │
   │  PostgreSQL              │        │   • Clinical trials + change-track │
   │  (TimescaleDB + pgvector)│        │   • Catalysts (upcoming events)    │
   │  ~80 tables = the truth  │        │   • Signals ("what changed")       │
   └──────────────────────────┘        │   • Forecasting (prob. of success) │
            ▲                          └───────────────────────────────────┘
            │                                       │
            ▼                                       ▼
   ┌────────────────────────────────────────────────────────────────────────┐
   │  [5] DELIVERY & SURFACES                                                 │
   │   News feed   •   Morning Brief   •   Alerts → human review → Email/Slack│
   │   Intelligence screens • Trial pages • Chat/RAG • Skills (.docx)         │
   └────────────────────────────────────────────────────────────────────────┘

   SUPPORTING INFRASTRUCTURE (the plumbing that makes all of the above run):
   ┌──────────┬──────────┬──────────┬──────────┬──────────┬────────────────┐
   │ FastAPI  │ Postgres │  Redis   │  Celery  │  MinIO   │   FreshRSS     │
   │ web API  │   the    │ job queue│ worker + │  file    │ self-hosted    │
   │ + serves │ database │ + cache  │  beat    │ storage  │ RSS aggregator │
   │ React UI │          │          │ (clock)  │ (S3)     │                │
   └──────────┴──────────┴──────────┴──────────┴──────────┴────────────────┘
                              ▲
                              │  public HTTPS via Cloudflare Tunnel
                         client's browser
```

**Walking the diagram.** Read it top to bottom as a conveyor belt. News and data enter at the top from
three kinds of source — RSS feeds, web pages with no feed (which we crawl quietly), and official
government/registry APIs. The **Ingestion** stage (box 1) brings each item in and applies cheap
fetch-time checks. The surviving items pass to **Filtering + AI Relevance** (box 2), where a low-cost AI
model reads each one, decides if it is genuinely on-topic, writes a structured summary, and collapses
duplicate retellings. Clean items are stored in the **database** (box 3), the single source of truth.
The **Intelligence layer** (box 4) reads from that same database to do the higher-order thinking —
tracking how clinical trials change, building a calendar of upcoming market-moving events, and
forecasting outcomes. Finally, **Delivery** (box 5) is where a human actually meets the intelligence:
the news feed, the morning brief, and alerts that a person reviews before they're emailed or posted to
Slack.

Underneath all five stages sits the **infrastructure** row. **FastAPI** is the web server that answers
the browser and *also serves the website itself* (so the whole product lives at one URL). **PostgreSQL**
is the database. **Redis** is both the job queue (handing background work to workers) and a fast cache.
**Celery** is the background-work system — a pool of *workers* doing the heavy lifting, and a *beat*
scheduler acting as the clock that fires jobs on a timetable. **MinIO** stores big files (raw HTML,
PDFs, screenshots, generated Word documents). **FreshRSS** is a self-hosted feed reader that quietly
polls publisher feeds for us. The whole machine is reached by clients over a **Cloudflare Tunnel** — a
secure outbound pipe that exposes the local PC to the internet without opening the home router.

---

## The end-to-end story: a single news item's journey

This is the spine of the entire platform. Follow **one press release** — say, a small biotech announces
positive Phase 3 results for a MASH (a fatty-liver disease) drug — from the publisher's website all the
way to the founder's morning brief. Each step names the subsystem that owns it.

1. **A publisher posts the story.** A biotech publishes a press release on its newsroom page, and it
   also goes out over a wire service (PR Newswire) and gets picked up by *Endpoints* and *FiercePharma*.
   The same news now exists in five places. *(Origin: the open internet.)*

2. **Discovery.** A background **Celery worker** finds it via one of three paths:
   FreshRSS picks up the publisher/wire feeds; a Google News keyword query for the drug catches the
   trade coverage; and the biotech's own newsroom page (which has no feed) is caught by the every-30-min
   **stealth crawl**. The crawl is "stealth" because most sites block robots, so the system disguises
   itself as a real Chrome browser and paces itself like a human. *(Subsystem: Data Ingestion & Scraping
   — [02-data-ingestion-and-scraping.md](02-data-ingestion-and-scraping.md).)*

3. **Fetch-time gates.** Each candidate passes cheap checks: have we seen this exact link before
   (dedup)? is the publisher blocked? does it hit an *exclude* word? does it mention a tracked
   drug/disease (the include-keyword **GATE**)? is it recent enough? Survivors are written to the
   database as a `RawDocument` + `Article` row with `status = processing`. *(Still Ingestion.)*

4. **Full text + date verification.** The system stealth-fetches the *real* article page (RSS only gives
   one sentence), extracts the full body with a tool called trafilatura, and reads the article's true
   published date off the page — dropping it if it's older than the freshness window. This is why the
   feed shows "today's news," not "whatever links happened to be on the page." *(Still Ingestion.)*

5. **AI relevance + enrichment.** The article goes to `enrich_article`, which calls the **"collation"**
   AI profile (a cheap, high-volume model). The AI returns a verdict — *relevant: true/false* — plus a
   structured analysis: an AI headline, a summary, the key facts, the event type (here: positive Phase 3
   readout), the companies and drugs involved, and a "so what" line. If the feed has AI relevance turned
   on and the model says *false*, the article is hidden (`filtered_out`). Otherwise an `ArticleAIAnalysis`
   row is written. *(Subsystems: Feed/Filtering — [03-feed-filtering-dedup-and-news.md](03-feed-filtering-dedup-and-news.md);
   AI Layer — [04-ai-llm-layer.md](04-ai-llm-layer.md).)*

6. **Same-story dedup.** The AI *summary* is turned into an embedding (a numeric fingerprint of meaning).
   Because all five outlets wrote near-identical summaries, the four later copies are recognized as the
   same story and marked `duplicate`, pointing back to the first. The feed will show one item with an
   "also reported by" list. *(Feed/Filtering.)*

7. **Scoring.** The article gets two transparent numbers: a **priority** band (High/Med/Low) and a
   **materiality** score (0–100). A Phase 3 readout for the tracked drug scores high on both, so it
   floats to the top of the feed. *(Feed/Filtering.)*

8. **It triggers an alert (maybe).** During enrichment, `_maybe_create_realtime_alert` checks the feed's
   alert criteria. A positive Phase 3 readout qualifies, so an `Alert` is created with
   `status = pending_review`. **Nothing is auto-sent.** It lands in a human review queue. A reviewer
   approves it — and approval is the *only* send trigger — at which point it goes out by email (to that
   feed's recipients) and to Slack. *(Subsystem: Alerts & Delivery —
   [08-alerts-briefs-and-delivery.md](08-alerts-briefs-and-delivery.md).)*

9. **It feeds the intelligence layer.** The same event updates other views: the drug's clinical trial
   is tracked for status changes; the readout confirms a **catalyst** on the events calendar; the
   **forecast** for that program updates; a **signal** ("what changed") appears in the bell.
   *(Subsystem: Intelligence — [05-intelligence-catalysts-signals-forecasting.md](05-intelligence-catalysts-signals-forecasting.md),
   Trials — [06-clinical-trials-and-investigators.md](06-clinical-trials-and-investigators.md).)*

10. **The founder sees it.** Next morning the founder opens the app. The **Morning Brief** — the default
    landing screen — summarizes what changed since last login, and this Phase 3 readout is right at the
    top with its AI headline, "so what," and materiality badge. The story made it from a publisher's
    website to a ranked line in the brief with **no human touching it until the alert review step**.
    *(Subsystem: Alerts & Delivery / Morning Brief.)*

```
publisher → discovery → gates → full-text+date → AI relevance+summary → dedup → score
   → (maybe) alert → human review → email/Slack    and in parallel →   intelligence layer
   → Morning Brief / News feed
```

---

## The major subsystems at a glance

| Subsystem | What it does in one line | Read more |
|---|---|---|
| **System Architecture & Runtime** | The nine cooperating services, how a browser click and a background job each flow, and the one-time DB bootstrap. | [01-system-architecture.md](01-system-architecture.md) |
| **Data Ingestion & Scraping** | Pulls raw news/trials/filings off ~1,000 sources via feeds, keyword queries, stealth crawl, and official APIs — politely, without getting blocked. | [02-data-ingestion-and-scraping.md](02-data-ingestion-and-scraping.md) |
| **Feed, Filtering, Relevance & News** | The five-sieve funnel (keyword gate → AI relevance → dedup → views → UI) and the news-reader screens. | [03-feed-filtering-dedup-and-news.md](03-feed-filtering-dedup-and-news.md) |
| **The AI / LLM Layer** | Every place the platform calls an AI model — three named "profiles" pointed at any of five providers, with cost metering. | [04-ai-llm-layer.md](04-ai-llm-layer.md) |
| **Intelligence: Catalysts, Signals, Forecasting** | The "so what?" brain — upcoming dated events, a "what changed" stream, the knowledge graph, and outcome forecasts. | [05-intelligence-catalysts-signals-forecasting.md](05-intelligence-catalysts-signals-forecasting.md) |
| **Clinical Trials & Investigators** | A living map of clinical trials, snapshot-and-diff change tracking, and screenable investigator (KOL) profiles. | [06-clinical-trials-and-investigators.md](06-clinical-trials-and-investigators.md) |
| **Ontology, Indications & Onboarding** | The list of tracked diseases (data, not code), bound to a public disease dictionary, plus the point-and-click "add a new disease" wizard. | [07-ontology-indications-and-onboarding.md](07-ontology-indications-and-onboarding.md) |
| **Alerts, Morning Brief & Delivery** | Decides what's worth telling someone, routes it through human review, and delivers by email/Slack; plus the default daily brief. | [08-alerts-briefs-and-delivery.md](08-alerts-briefs-and-delivery.md) |
| **The Data Model** | The ~80-table PostgreSQL database — the single source of truth — grouped by domain with the hot data path traced. | [09-data-model.md](09-data-model.md) |
| **Auth, Multi-Tenancy & Permissions** | Login, signed tokens, two roles + fine-grained permissions, and the (dormant) multi-tenant scoping. | [10-auth-tenancy-and-permissions.md](10-auth-tenancy-and-permissions.md) |
| **Workflows, Skills, Chat & Entities** | The "do something with the intelligence" layer — recurring digests, house-style .docx generators, a citation-grounded chat, and the company/drug knowledge base. | [11-workflows-skills-chat-and-entities.md](11-workflows-skills-chat-and-entities.md) |
| **Deployment, Environments & Operations** | How it actually runs: one Windows PC, two Docker stacks (prod + staging), the Cloudflare tunnel, and the promote-by-merge-and-rebuild flow. | [12-deployment-environments-and-operations.md](12-deployment-environments-and-operations.md) |

---

## The technology stack

| Technology | What it is, in plain terms | Why it's used here |
|---|---|---|
| **Docker / Docker Compose** | Packages each program in an identical, isolated box; one recipe file starts the whole fleet. | Lets nine services run side by side reliably on one machine and boot the same way every time. |
| **FastAPI (Python)** | The web server / backend "brain" that answers the app's requests. | Fast, modern, and it serves *both* the API and the website itself, so the product lives at one URL. |
| **React + Vite (TypeScript)** | The front-end — the screens the user clicks through, bundled into static files. | A single-page app that feels instant; built once and served by FastAPI (no separate web host). |
| **PostgreSQL** | The relational database — the system's long-term memory (~80 tables). | The single source of truth for every article, trial, alert, and config row. |
| **TimescaleDB** (Postgres add-on) | Makes huge time-stamped tables stay fast as they grow. | The high-volume tables (`articles`, `raw_documents`) are time-series and must not slow down. |
| **pgvector** (Postgres add-on) | Lets the database store and search "embeddings" — numeric fingerprints of text meaning. | Powers semantic dedup ("same story?") and AI search/chat over the archive. |
| **Redis** | A fast in-memory store; here it's both a job queue and a cache. | Hands background jobs from the scheduler to the workers, and caches things like Google News decodes. |
| **Celery (worker + beat)** | Python's background-job system — workers do the heavy work, "beat" is the scheduler clock. | Keeps slow work (scraping, AI calls) off the website so screens stay snappy and crashes stay isolated. |
| **MinIO** | A self-hosted clone of Amazon S3 file storage. | Stores big files: raw HTML, PDFs, page screenshots, and generated branded Word (.docx) alerts. |
| **FreshRSS** | An off-the-shelf self-hosted RSS feed reader. | Continuously polls publisher feeds so our workers just collect a fresh "inbox" of headlines. |
| **Scrapling / stealth Chromium** | A toolkit that impersonates a real Chrome browser at the network level. | Lets the crawler read sites that actively block robots, escalating to a real browser or proxy only when needed. |
| **trafilatura / newspaper3k** | Open-source libraries that extract the real article text from cluttered web pages. | Pull clean body text out of pages full of menus, ads, and footers. |
| **LLM providers (OpenAI, Anthropic/Claude, Google Gemini, DeepSeek, local Ollama)** | The AI models that read and write English. | Read every article for relevance, write summaries/alerts/briefs, answer chat — swappable per "profile" with no restart. |
| **Cloudflare Tunnel** | A secure outbound pipe from the PC to Cloudflare's network. | Exposes the local machine to clients on the internet without opening the home router or revealing its IP. |
| **Alembic** | A database migration tool (versioned, repeatable schema changes). | Builds and evolves the database schema safely on every deploy. |
| **Electron** (optional) | Wraps the web app as an installable Windows desktop program. | An alternate way for the owner to run the same UI as a desktop app. |

---

## How the product is operated

The whole platform runs on **one always-on Windows PC**, inside Docker, with **two isolated stacks on
that same machine**: **Production** (the live system clients use, which is the local `main` git branch,
Docker project `pharma_ci`, exposed over a Cloudflare Tunnel) and **Staging** (a private sandbox — a
sibling git "worktree" on the `staging` branch, Docker project `pharmaci_staging`, local-only). There
is **no git remote** and **no separate website host**: the API container serves the built React app, so
the tunnel only ever points at one thing (`localhost:8000`). Shipping a change means **test on staging,
then promote** — a *local* `git merge staging → main` plus a full Docker rebuild — driven end-to-end by
`Promote-StagingToProduction.ps1`, which backs up the database first and can roll back cleanly. Day-to-day
reliability comes from a 5-minute self-healing watchdog, nightly off-site OneDrive backups, an
autostart-at-logon task, and a schema "reconcile" step that prevents a rebuild from taking production
down. Full details (every script, every gotcha) are in
[12-deployment-environments-and-operations.md](12-deployment-environments-and-operations.md).

---

## Honest state of the platform

PharmaPulse CI is, candidly, a **genuinely sophisticated and unusually broad system** — and it was
built largely by directing AI rather than by a traditional engineering team. The breadth is real: a
polite 1,000-source crawler with anti-bot stealth and self-healing, a multi-stage AI relevance and
dedup funnel, a swappable multi-provider LLM layer with cost metering, clinical-trial change tracking,
a forecasting engine that honestly labels what's modeled vs. estimated, a human-in-the-loop alerting
pipeline with email/Slack delivery, and a no-code "onboard a new disease in minutes" engine. That is a
lot of working machinery, and the architecture is sound in its bones — interactive and background work
are cleanly separated, the database is the single source of truth, and AI keys never touch the browser.

The honest flip side is the **structural risks that come with running a young product on one machine**.
There is **one Celery worker process** doing all background work, so a backlog (say, the AI-enrichment
queue) delays everything downstream, and there is no horizontal scaling — growth is "buy a bigger PC"
until the system is re-architected for a cluster. The entire stack is **single-machine Docker on one
Windows PC**: no redundancy, so that PC is a single point of failure (mitigated, not eliminated, by the
watchdog and off-site backups). There is **no git remote** — the only copy of the code history lives on
that machine, which is both a continuity risk and a missing safety net. And **schema migration is
fragile**: a fresh boot runs a long serial chain of ~120 setup scripts plus a self-heal step, and that
chain is the most delicate part of any rebuild (it has caused a real outage before, which is exactly why
the reconcile step now exists). None of these are reasons to doubt the product — they are the normal
"we've proven it works, now harden it for scale" items, and naming them plainly is the right posture
walking into the tech meeting.

---

## What to know walking into the tech meeting

Crisp talking points you can say, and the questions the team is likely to raise.

- **"It's a fleet of nine cooperating services on one machine, split into interactive vs. background
  work on purpose."** The website (FastAPI) stays fast because the heavy scraping/AI work runs in
  Celery workers off a Redis queue — a crash in one doesn't take down the other.

- **"Follow one article end to end."** Be ready to narrate the journey above (publisher → ingest → AI
  relevance → dedup → score → human-reviewed alert → morning brief). It's the best way to show you
  understand the whole system, and it touches every subsystem.

- **"We watch ~1,000 sources three ways and we never get blocked by accident."** FreshRSS feeds, Google
  News keyword queries, and a stealth crawl of feed-less pages — plus official APIs for
  ClinicalTrials.gov, FDA, PubMed, and SEC (we never scrape those). Likely question: *"What's your
  anti-bot strategy?"* → layered: spoofed-Chrome fingerprint, human-like pacing, rate limits,
  residential proxies, request jitter.

- **"Nothing is auto-sent — a human approves every alert."** This is the strongest trust talking point.
  The tradeoff to acknowledge: delivery throughput depends on a reviewer being available.

- **"The AI relevance gate is our biggest single point of failure."** A model swap can silently starve
  every feed at once. Cite the **June 2026 DeepSeek incident** (relevance pass-rate fell ~95% → ~30%)
  and the per-feed `ai_relevance_enabled` kill-switch. Likely question: *"How do you monitor relevance
  pass-rate?"* → per-feed fetched/kept/filtered stats exist; an automatic alarm does not yet.

- **"Adding a new disease is no-code."** Tracked diseases are data, not hardcoded; an admin wizard
  onboards a new indication in minutes (the recent "Breast Cancer HR+/HER2-" onboarding proves it).

- **"The forecasting layer shows its work."** It clearly labels what's statistically modeled (real base
  rates + a trained model) vs. LLM-estimated vs. heuristic — so analysts can trust it in front of a
  director. Likely question: *"Is the probability real or made up?"* → it's an LLM estimate
  mathematically anchored to statistical signals, and the system grades its own past forecasts.

- **"One URL serves both the API and the website, behind a Cloudflare Tunnel."** No separate frontend
  host, no CORS headaches. Likely question: *"How do you deploy?"* → test on staging, then merge
  staging→main and rebuild; there's no hot-reload in the live containers.

- **Honest risks to raise yourself (don't wait to be asked):** single Celery worker, single-machine
  Docker (one PC = single point of failure), **no git remote**, and the fragile ~120-script schema
  bootstrap. Frame them as the "harden for scale" backlog, with the watchdog, backups, and the
  schema-reconcile self-heal as the guardrails already in place.

- **Likely question: *"Where's the source of truth?"*** One PostgreSQL database (~80 tables). Note the
  one nuance: the desktop/browser app keeps a *tiny separate local* store for personal Summarize
  history and templates — not the same data, a common point of confusion.

- **Likely question: *"What's the freshness cadence?"*** Publisher feeds within ~20 min, the listing
  crawl every ~30 min, Google News every 2h; intelligence syncs run nightly; the digest flushes at
  07:00 UTC. All cadences live in one place (`celery_app.py`).

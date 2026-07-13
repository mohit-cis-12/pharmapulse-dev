# 13 — Glossary & Tech-Meeting Cheat-Sheet
> As of 2026-06-18. Part of the PharmaPulse CI Platform Architecture handbook.

## In one paragraph (plain English)
This is your pocket reference for the whole platform — every technical word, every acronym, and the
questions the engineering team is most likely to throw at you, with confident, honest answers you can
say out loud. It is not a new subsystem; it is the index card you keep on the table during the meeting.
If a term confuses you mid-conversation, it is in the A-Z glossary below. If you want to sound like you
know exactly where the bodies are buried, use the "smart questions to ask" and "red flags to listen for"
sections.

## Why it exists
You built this product by directing AI, but you cannot read the code. In a room full of engineers, the
risk is not that you are unintelligent — it is that one undefined acronym ("the HNSW index on pgvector
backs the RAG retrieval") makes you go quiet, and you lose command of your own meeting. This sheet
closes that gap. It lets you (a) translate any jargon back to plain English instantly, (b) answer the
hard questions about scaling, cost, security, and accuracy without bluffing, and (c) ask questions sharp
enough that the team knows you understand the machine you commissioned.

## How to use this sheet
- **Before the meeting:** read the glossary once, top to bottom. You don't need to memorise it — just
  recognise the words so none of them surprise you.
- **During the meeting:** keep it open. When someone says a term, glance down; the definition is written
  in language you can repeat verbatim.
- **The four power sections** are at the end: the 10 likely questions (with your answers), the 10 smart
  questions to ask back, the acronym table, and the red-flags list. Those are your offence and defence.
- **One rule of honesty:** where something is half-built or fragile, this sheet says so. It is far
  stronger to say "that part is laid in but not yet wired" than to be caught claiming it works.

```
        WHAT THE PLATFORM ACTUALLY DOES, IN ONE LINE
  publishers / databases ──► scrape & gate ──► AI reads & scores ──► feed, alerts, forecasts
        (Chapter 2)            (Ch. 2-3)         (Ch. 3-5)            (Ch. 3, 5, 8)
```

---

## Plain-English glossary (A-Z)

*General technology terms and this platform's own domain terms, mixed together and sorted A-Z. Each
definition is written so you can say it out loud.*

**AdComm (FDA Advisory Committee meeting)** — A public meeting where outside experts advise the FDA on
whether to approve a drug. We scrape the FDA's AdComm calendar weekly and store these as dated
catalysts.

**Alert profile** — The AI configuration used for all *polished writing*: alerts, the Summarize hub, the
morning brief, battlecards, "So What?" synthesis, the chat agent, and forecasts. Defaults to OpenAI's
`gpt-4o-mini`. Distinct from the collation profile.

**API (Application Programming Interface)** — A defined "front door" one program uses to talk to another.
Our backend exposes an API the browser app calls; we also *consume* outside APIs (ClinicalTrials.gov,
OpenAI, etc.).

**Article** — The cleaned, normalised news item the app actually shows you. Created from a RawDocument.
Starts life with `status=processing` and only becomes visible after the AI enriches it.

**ArticleAIAnalysis (enrichment row)** — The structured AI read written alongside a surviving article:
headline, summary, key facts, event type, companies, products, priority, materiality, and a competitive
"so what". When it lands, the article's status becomes `processed`.

**AUTH_SECRET_KEY** — The secret string the server uses to sign login tokens. It is a hard startup gate:
if it is blank, the API refuses to boot. (Worker/scheduler are unaffected — they don't load that code.)

**Backup / restore / DR (Disaster Recovery)** — Nightly off-site copies of the database and file storage
(to OneDrive, 14-day retention) plus scripts to restore them. "DR" is the broader question of how we get
running again after a disaster.

**Base rate / reference class / LOA (Likelihood of Approval)** — The historical success probability for a
drug *like this one* (its phase × therapy area × mechanism). LOA is computed by multiplying published
phase-transition success rates. Every forecast is pulled toward this statistical anchor.

**Battlecard** — An auto-generated competitor one-pager: who they are, their pipeline, recent moves, and
what it means for us. Written by the alert profile.

**Beat (Celery Beat)** — The scheduler "clock". It triggers every recurring job (scraping, syncs,
forecasts) on its timetable. The timetable is fixed at process start, so changing it needs a restart.

**Brier score** — A scorecard for forecast accuracy: the average of (predicted probability − actual
outcome) squared. Lower is better. We use it in a self-grading loop to track how good our predictions
are over time.

**Broker** — The middleman queue between the job-requester and the job-doer. Here it is Redis: a job is
dropped in the broker, a worker picks it up. (See *queue*.)

**Bucket** — A named folder in object storage (MinIO/S3). We have buckets for raw HTML, PDFs,
screenshots, and finished branded alert documents.

**Cache** — A fast, temporary store of recent results so we don't redo expensive work. Redis (DB 0) is our
general cache; e.g. decoded Google News links are cached for 30 days so we only ask Google once.

**Calibration ("keep 0.7")** — The correction we apply because AI models are overconfident: our `predict()`
keeps only 70% of the model's deviation from the statistical anchor, then clamps the result to 1-99%. The
number you see is an AI estimate, mathematically dragged back toward reality.

**Catalyst** — An upcoming dated event that can move a drug program or a stock: a trial readout, a PDUFA
date, an AdComm meeting, a conference presentation, or an earnings call. Stored with a type, date,
confidence, and source.

**Celery** — Python's background-job system. It has four parts: the **worker** (does slow jobs), **beat**
(the scheduler), the **broker** (Redis queue), and **Flower** (a monitoring dashboard on port 5555).

**Collation profile** — The AI configuration for *high-volume reading*: the relevance verdict plus
per-article enrichment. It runs on *every* article, so it defaults to a free local model. Switching it to
DeepSeek in June 2026 silently broke relevance (see gotchas). The single most important AI setting.

**Container** — One isolated program packaged with everything it needs to run, so it behaves the same on
any machine. PharmaPulse is nine containers running together.

**CORS (Cross-Origin Resource Sharing)** — A browser security rule about which websites may call our API.
Ours defaults to "allow everyone" (`*`) when the `WEB_ORIGINS` setting is blank — fine on one PC, but it
should be locked to the team's URL for a shared deployment.

**content_hash / url_hash** — Two SHA-256 fingerprints computed at ingest to catch exact duplicates: one
of the normalised web address, one of the first 2000 characters of cleaned text. (Meaning-based
duplicate detection happens later — see *semantic dedup*.)

**Database** — The system's permanent, organised memory. Ours is PostgreSQL.

**Date / recency verification** — The rule that drops anything older than the recency window (default 24
hours). For news scraped off listing pages, we re-open the actual article to confirm its real publish
date, and drop it if we can't verify the date is recent (commit 4f39658).

**Deployment** — The act of putting a new version of the software live. Ours is a "test on staging, then
promote to production" flow; because code is baked into the container image, a deploy means rebuilding
the image, not a live hot-reload.

**Docker / Docker Compose** — Docker is the tool that runs containers. Docker Compose is the recipe file
(`docker-compose.yml`) that starts all nine of our containers together on a shared private network where
they find each other by name.

**DOM signature** — A fingerprint of a web page's structure (its tag counts). If a page's structure
shifts a lot *and* we suddenly find zero articles, that flags a likely "the website changed and broke our
parser" and we automatically downgrade that source.

**Embedding** — A list of 1024 numbers that captures the *meaning* of a piece of text. Two texts with
similar meaning have similar number-lists. We store these in pgvector and compare them to find related
articles (this powers semantic dedup and RAG).

**Enrichment** — See *ArticleAIAnalysis*. The AI's structured read of an article.

**Exclude-before-include** — The deliberate filter ordering: an "exclude" keyword kills an article *even
if* an "include" keyword also matched. This is the trick that stops "MASH" the disease from picking up
"M\*A\*S\*H" the TV comedy.

**FastAPI** — The Python framework our backend is built on. The `api` container both answers every browser
request *and* serves the built web app, so the whole product lives at one web address.

**Feature flag** — An on/off switch in config (e.g. `use_feed_dispatchers`, `INGEST_NM_ENABLED`). Several
are read only once when the process starts, so flipping one needs a worker/scheduler restart.

**feed_key** — The short tag (e.g. `MASH`, `BC_HRP`) stamped on every article and source saying which
indication it belongs to. With the "expand" flag off (the default), this single tag *is* how feed
membership is decided.

**FreshRSS** — A self-hosted news-feed reader we run. It polls publisher RSS feeds twice an hour on its
own schedule; our workers then pull the unread items from it. It needs a one-time manual setup wizard
before it works.

**Greader / Google Reader API** — The protocol our workers use to pull items out of FreshRSS (it speaks
the old Google Reader format at `/api/greader.php`).

**Grounded-or-silent** — Our safety rule for AI writing: never state a number or claim without a citation
or a base rate behind it. If there's no evidence, the system stays silent rather than inventing.

**Heuristic fallback** — A simple, non-AI behaviour used when no model is configured or an AI call fails
(e.g. checking text length instead of asking for a relevance verdict). It keeps the pipeline from
crashing.

**HNSW** — The specific index type (inside pgvector) that makes "find the most similar articles" fast even
across many records. You don't need the internals — just "the thing that makes semantic search quick".

**Hypertable** — A regular Postgres table that TimescaleDB automatically slices into time-chunks for
speed on huge time-series data. We have a few (articles, raw documents, crawl runs, LLM usage).

**Indication / therapy area** — A specific disease we track (e.g. MASH, breast cancer HR+/HER2−). Stored
one row per indication in the `therapy_areas` registry. "Indication", "therapy area", and "feed" are used
fairly interchangeably here.

**INGEST_NM_EXPAND (the "red herring")** — A config flag, default OFF, controlling a fancier feed-
membership scheme. Because it's off, the `article_feeds` and `feature_flags` tables are *empty on
purpose* — that's expected, not a bug. The fancier plane is built but dormant.

**init container chain** — A one-shot startup container that runs the database migration and ~120 small,
re-runnable setup scripts to build and seed the schema, then exits. The `api` and `worker` wait for it to
finish successfully before they start.

**JWT (JSON Web Token)** — A small, signed text token the server hands you when you log in. Your browser
sends it back on every request to prove who you are. Signed with `AUTH_SECRET_KEY` so it can't be forged.

**Keyword gate** — The cheap, no-AI first filter at ingest: block bad publishers, allow trusted sources,
apply exclude keywords (before include), require a tracked drug/disease term, and enforce the recency
window. Survivors become articles.

**LLM (Large Language Model)** — The text-reading and text-writing AI we call out to (OpenAI, Claude,
Gemini, DeepSeek, or a local model). The "brain" behind relevance scoring, enrichment, and all
generation.

**Magnitude / severity** — A catalyst's rule-based 0-100 importance score (base by type × trial phase ×
date confidence) and its high/medium/low tier. Fully auditable; no AI in the loop.

**Materiality** — A transparent 0-100 importance score shown as the badge on each feed row. Built from
event weight × priority × source tier, with a −45 cut if the article isn't really *about* the topic.
Rule-based, not a black box.

**MinIO** — Our self-hosted, S3-compatible object storage for large files (raw HTML, PDFs, screenshots,
branded alert documents). Think "our own private Amazon S3 on the same PC".

**MoA (Mechanism of Action)** — How a drug works biologically. We map this with a hand-curated dictionary
(`moa.py`), deliberately chosen over the LLM for accuracy.

**MONDO (Mondo Disease Ontology)** — A free, public dictionary of ~30,000 diseases with their synonyms and
hierarchy. We copy in a release and bind each of our indications to the right disease node, so we can roll
up "show me everything under liver disease" and correctly tag content.

**Muted shelf** — A reversible, audited suppression list: you can mute an article, a source, or an event
type, and it disappears from the feed. The "never get blindsided, but never get spammed" control.

**Ontology / binding / xref** — The ontology is the disease dictionary (MONDO). *Binding* is pointing one
of our indications at its MONDO disease node. An *xref* is a mapping from a MONDO term to another coding
system (e.g. MeSH for PubMed), so we can query outside databases without hand-built lists.

**PDUFA (Prescription Drug User Fee Act)** — In practice, the deadline by which the FDA must decide on a
drug. The highest-impact catalyst type.

**pgvector** — The Postgres extension that lets our database store and search embeddings (meaning-
fingerprints). Powers semantic dedup and RAG.

**PostgreSQL (Postgres)** — Our main database — the official system of record. Bundled with TimescaleDB
and pgvector in one image. It publishes no public port, so it's only reachable inside the private
network.

**PQL** — A short, one-line query language for non-engineers to ask questions of our trials/investigators
data. It compiles down to safe database queries via the screening engine.

**Priority floor** — A separate High/Med/Low/Ignore band from materiality. The priority the analyst set
in a keyword rule acts as a *floor*, so an article never ranks lower than the analyst asked for.

**Profile (AI profile)** — A named AI job role (collation, alert, scrape) that maps to one vendor + one
model, stored one row per profile. The key idea: change the model for a *job* in one place, everywhere
that job runs updates.

**Provider** — The AI vendor or runtime behind a profile: OpenAI, Anthropic (Claude), Gemini, DeepSeek,
or Ollama (free, local, no key needed).

**Proxy / residential proxy pool** — Optional rented IP addresses we route scraping through to avoid being
blocked. It's an optional "Tier 3" — off by default, which means a single tough source can block us.

**Queue** — A waiting line for jobs. A scheduler drops work into a queue; workers pull it out and run it.
We have six named queues (lanes), each with its own speed limit (e.g. enrichment is throttled to protect
AI quotas).

**RAG (Retrieval-Augmented Generation)** — Answering a question *only* from real retrieved archive
articles (forcing [N]-style citations) instead of from the model's memory. "Show your sources or say
nothing."

**RawDocument** — The raw captured content (snippet or full text) for one web address, before cleanup. The
article is made from it.

**RBAC (Role-Based Access Control)** — Permissions by role. We have two real roles: **admin** (every
power) and **member** (powers granted individually). The frontend hides modes you can't use; the backend
also enforces it.

**Recency window** — How fresh an item must be to survive (default 24 hours). See *date verification*.

**Redis** — A super-fast in-memory store doing two jobs at once: the Celery broker (job queue) and the
general cache.

**Relevance gate** — The LLM's yes/no verdict on whether an article is genuinely relevant. It only drops
articles when a feed's `ai_relevance_enabled` switch is on, and a *missing* verdict defaults to "yes"
(fails open). The biggest single point of fragility in the news pipeline.

**RSS (Really Simple Syndication)** — A standard format publishers use to broadcast "here are my latest
articles". FreshRSS collects these for us.

**Read-through** — How an event about one drug ripples to others: a rival's good data is bad news (a
negative read-through) for your competing drug. Computed from the "competes_with" links in the knowledge
graph.

**S3** — Amazon's object-storage standard. MinIO speaks the same language ("S3-compatible") so tools that
know S3 work with our self-hosted storage.

**Scrape profile** — The AI configuration used specifically for scraping-assist tasks. The third profile
type, alongside collation and alert.

**Semantic dedup (Level 3)** — Collapsing two articles that re-tell the *same story in different words*,
by comparing their AI-summary embeddings (cosine similarity ≥ 0.88), within the same feed and a 14-day
window. The newer one is marked as a duplicate of the earlier.

**SPA (Single-Page Application)** — A web app that loads once and then updates in place without full page
reloads. Ours is built with React + Vite and also packaged as a Windows desktop app via Electron.

**Source** — One monitored website or API endpoint, a row in the `sources` table. Its `scraping_method`
(rss / scrapy / playwright / api) decides which engine fetches it.

**Stealth fetch** — Fetching a page while impersonating a real Chrome browser, escalating from plain HTTP
→ stealth browser → proxied browser, to slip past anti-bot blocks.

**strict_topic_match** — A guard added after the June 2026 starvation incident: a shared big-pharma
*company name* alone is no longer enough to route an article to a feed — the actual disease/drug topic
must match.

**subject_match** — Whether the feed's topic is what the article is *actually about*, versus a passing
mention. "False" triggers the heaviest materiality cut and is hidden by the default view.

**Tailscale** — A private, VPN-like mesh network the team uses to reach the app securely off the one
machine it runs on, without exposing it to the open internet.

**Tenant / multi-tenancy** — The concept of separating one customer's data from another's. The plumbing
is built (every user has a `tenant_id`, a fail-closed Scope Gateway enforces visibility), but every
current user is "internal" (`tenant_id = NULL`, sees everything) — so it's laid-in but dormant.

**TimescaleDB** — A Postgres add-on that makes huge time-stamped tables fast by auto-slicing them into
time chunks (see *hypertable*).

**uvicorn / worker (web)** — uvicorn is the program that actually runs our FastAPI app. We run 2 uvicorn
workers (parallel copies) in production, with auto-reload OFF.

**View / lens** — A named saved set of feed filters (e.g. "Leadership brief", "Deep monitoring"). The
default view shapes what the feed shows by default.

**Watchlist / "My Assets"** — A user's saved set of drugs/companies they care about; the position-watch
features read from it.

**Webhook** — A "reverse API call": instead of us polling for news, an outside system pushes us a message
when something happens. (General term; relevant if the team proposes push-based integrations.)

**Word-bounded match** — Keyword matching that only fires on a whole word: "MASH" matches "MASH treatment"
and "(MASH)" but not "GoulasMASHi". Prevents false hits inside longer words.

---

## Acronyms quick-reference

| Acronym | Stands for | In one line |
|---|---|---|
| **AdComm** | (FDA) Advisory Committee | Public expert meeting advising the FDA on a drug |
| **API** | Application Programming Interface | The defined "front door" one program uses to call another |
| **CORS** | Cross-Origin Resource Sharing | Browser rule for which sites may call our API |
| **CT.gov** | ClinicalTrials.gov | The US government registry of clinical trials we pull from |
| **DAG** | Directed Acyclic Graph | A hierarchy with multiple parents and no loops (MONDO is one) |
| **DR** | Disaster Recovery | The plan for getting running again after a failure |
| **DOM** | Document Object Model | The structural tree of a web page |
| **FDA** | Food and Drug Administration | The US drug regulator |
| **HNSW** | Hierarchical Navigable Small World | The index that makes semantic search fast |
| **JWT** | JSON Web Token | The signed login token your browser carries |
| **LLM** | Large Language Model | The text AI we call (OpenAI, Claude, etc.) |
| **LOA** | Likelihood of Approval | Historical odds a drug like this gets approved |
| **MoA** | Mechanism of Action | How a drug works biologically |
| **MONDO** | Mondo Disease Ontology | Free public dictionary of ~30,000 diseases |
| **PDUFA** | Prescription Drug User Fee Act | The FDA's decision deadline for a drug |
| **PQL** | (PharmaPulse) Query Language | One-line query language for trials/investigators |
| **RAG** | Retrieval-Augmented Generation | Answer only from retrieved, cited sources |
| **RBAC** | Role-Based Access Control | Permissions by role (admin / member) |
| **RSS** | Really Simple Syndication | Standard "latest articles" feed format |
| **S3** | Simple Storage Service | Amazon's object-storage standard (MinIO mimics it) |
| **SPA** | Single-Page Application | A web app that updates in place, no full reloads |
| **SQL** | Structured Query Language | The language for talking to the database |
| **TTL** | Time To Live | How long a token/cache entry stays valid |
| **VPN** | Virtual Private Network | A private network tunnel (Tailscale is VPN-like) |

---

## The 10 questions the tech team is most likely to ask — and how to respond

**1. "How does this scale? It's all on one machine, right?"**
Yes — today it runs as nine containers on a single host via Docker Compose, with no load balancer or
clustering, so scaling is vertical (a bigger machine) for now. That is a deliberate, cost-conscious
choice for the current user count, not an accident. The honest next step when we grow is to split the
database, object storage, and workers onto separate hosts — I'd want a plan for that before we onboard
paying tenants.

**2. "There's basically one worker pool — what happens when jobs pile up?"**
We do have six separate job lanes (queues) with tuned concurrency — for example, the enrichment lane is
deliberately throttled (~4 at a time) to respect AI provider quotas. The known catch is that the news
feed *inner-joins* articles to their AI analysis, so if the enrich queue backs up, new articles stay
invisible until they're processed. I'd want to know our current enrich backlog and at what volume that
lane becomes the bottleneck.

**3. "How is uptime handled if it's on one PC?"**
There's a watchdog that auto-restarts the app, every container is set to `restart: unless-stopped`, and
deploys go through a staging-then-promote flow with a health check and rollback instructions. It's
honest to say we don't yet have datacenter-grade redundancy — if the single machine dies, we're down
until it's back or restored from backup. That's an acceptable risk at our stage but a real one to retire
before enterprise customers.

**4. "What about security — who can get in, and is data isolated?"**
Login uses signed JWT tokens, passwords are bcrypt-hashed, the database publishes no public port, and the
team reaches the app only over Tailscale (a private network), not the open internet. Permissions are
role-based (admin vs member). The multi-tenant isolation needed to sell to multiple pharma companies is
built and fail-closed, but dormant today since everyone is internal — turning it on safely is a known
piece of work.

**5. "LLMs hallucinate. How do you keep the AI from making things up?"**
Three guardrails. First, "grounded-or-silent": the system won't state a number or claim without a
citation or a base rate behind it, and RAG answers force real source citations. Second, the high-stakes
scores — materiality and catalyst magnitude — are rule-based, not AI, so they're fully auditable. Third,
forecasts are mathematically dragged back toward statistical base rates (we keep only 70% of the model's
overconfident deviation).

**6. "What do the LLM calls cost us, and is that controlled?"**
Cost is controlled by design: the *high-volume* job (reading every article — the collation profile)
defaults to a free local model, while the paid models are reserved for lower-volume polished writing (the
alert profile). There's a usage-ledger table built to track per-call cost, but I'll be candid — it's
currently only written by a test, not by live call sites, so we don't yet have real spend telemetry.
Wiring that up is something I'd prioritise.

**7. "What's the backup and disaster-recovery story?"**
Nightly, off-site to OneDrive: a database dump plus the file storage, with 14-day retention. Restores
default to rehearsing into *staging* first, and restoring into production requires typing "PRODUCTION"
to confirm. The line I hold onto: a backup you've never restored is only a hope, which is exactly why the
restore-into-staging rehearsal is built in.

**8. "How hard is it to add a new disease/indication?"**
Genuinely easy by design — no new scheduled job per indication. You create the registry row through the
onboarding wizard, the AI proposes keywords and a CT.gov query, an analyst approves, you bind it to its
MONDO disease node, and the existing fetch loop picks it up on the next pass. There's even a bulk-onboard
path built for 1,000-3,000 indications, though we run far fewer than that today.

**9. "What's the test coverage like?"**
I'll be straight: our tests are mostly standalone scripts rather than a full automated runner suite, and
some assume default credentials that don't exist in this environment. The strongest safety net is
operational — the staging-then-promote flow with health checks and automatic DB backup before every
promote — rather than deep unit-test coverage. Improving real test coverage is a fair thing for the team
to push on.

**10. "What actually breaks when you deploy?"**
The most fragile moment is a fresh boot: the init container runs ~120 serial setup scripts, and if any
one fails, the API and workers won't start. Two host-level gotchas bite people: the stealth browser needs
`shm_size: 1gb` (it crashes on Docker's default 64MB), and the API won't boot at all if `AUTH_SECRET_KEY`
is blank. And because code is baked into the image, a deploy is a rebuild, not a hot reload.

---

## Smart questions the founder can ASK the tech team

1. "We switched the collation model to DeepSeek in June and relevance pass-rate fell from ~95% to ~30%.
   What's our guardrail so a model swap can't silently starve the feed again?"
2. "The feed inner-joins articles to their AI analysis — what's the current enrich-queue backlog, and at
   what article volume does that lane become our bottleneck?"
3. "Two ingest paths exist behind feature flags — the legacy hardcoded beats and the registry-driven
   dispatcher. Which one is actually live in production right now, and what's the plan to converge them?"
4. "Google News links are opaque wrappers only Google can decode, cached 30 days. What's our exposure if
   Redis goes down or Google changes the format — and is the proxy pool on?"
5. "Multi-tenancy is built but dormant. What's the concrete checklist to safely turn it on before we sign
   a second pharma customer?"
6. "The LLM usage ledger is only written by a test today. When can we have real per-call cost telemetry,
   broken down by workload and model?"
7. "We're single-host with vertical scaling only. At what user or article volume do we *have* to split
   the database and workers onto separate machines, and what's that migration look like?"
8. "Date verification drops any article whose page-date we can't parse — could an aggressive site layout
   silently starve a feed, and do we alert when a source's pass-rate collapses?"
9. "The init chain is ~120 serial scripts and any failure blocks boot. Can we make it more resilient or
   at least faster to diagnose when one fails?"
10. "Forecasts keep only 70% of the model's deviation and we track a Brier score. What does our actual
    track record look like so far — are we beating the base-rate baseline?"

---

## Red flags to listen for

*If an engineer says one of these, it deserves a follow-up — not because they're wrong, but because it
signals a risk or a misunderstanding worth pinning down.*

- **"It just works, don't worry about it."** — Nothing here "just works"; everything has a mechanism. Ask
  *how*. This sheet exists precisely so that answer isn't acceptable.
- **"The empty `article_feeds` / `feature_flags` tables are a bug."** — They're empty *on purpose*
  (`INGEST_NM_EXPAND` is off by default). Someone calling that a bug hasn't read how feed membership
  actually works today.
- **"We don't really need the 1gb shared-memory setting."** — Drop `shm_size: 1gb` and the stealth
  browser crashes, silently breaking full-text scraping. That setting is load-bearing.
- **"Let's just point everyone at the open internet / we don't need Tailscale or CORS locked down."** —
  CORS defaults to wide-open when `WEB_ORIGINS` is blank; the private-network access is a real security
  control, not optional polish.
- **"The relevance AI is bulletproof."** — It's the single biggest fragility in the news pipeline; it
  silently dropped ~70% of real articles after one model swap. The right answer is "here's our kill-switch
  and our monitoring", not "it's fine".
- **"Just run `docker compose down -v` to reset it."** — The `-v` flag deletes the volumes, i.e. the
  whole database and all files. In the production folder that is the nuclear button.
- **"Tests are green, we're good to ship."** — Our tests are mostly standalone scripts, not a
  comprehensive suite; "green" may mean less than it sounds. The operational safety net (staging +
  backups) is what actually protects production.
- **"We can flip that feature flag live."** — Many flags are read once at process start; flipping one
  does nothing until the worker/beat restart. Watch for someone assuming an instant effect.
- **"The cost ledger shows our spend."** — It's only written by a test today. Treat any claim of "real"
  LLM-cost figures from it with suspicion until it's wired to live call sites.

## How it connects to the rest of the platform
This chapter is the index to all the others. The general-tech and runtime terms (container, Compose,
Redis, Postgres, init chain, Tailscale, CORS, shm_size) come from **Chapter 1 (System Architecture)** and
**Chapter 12 (Deployment & Operations)**. The ingestion terms (stealth fetch, keyword gate, date
verification, DOM signature) come from **Chapter 2 (Data Ingestion & Scraping)**. The feed/AI terms
(relevance gate, enrichment, materiality, semantic dedup, views, muted shelf, feed_key) come from
**Chapter 3 (Feed, Filtering & News)** and **Chapter 4 (AI/LLM Layer)**. The forecasting terms (catalyst,
base rate, LOA, Brier, calibration, read-through) come from **Chapter 5 (Intelligence & Forecasting)**.
The disease-dictionary terms (MONDO, binding, xref, indication, PQL) come from **Chapter 6 (Clinical
Trials)** and **Chapter 7 (Ontology & Onboarding)**. The security terms (JWT, RBAC, tenant, Scope
Gateway) come from **Chapter 10 (Auth & Tenancy)**.

## What to know for the tech meeting
- This is your translation layer — keep it open. Any word an engineer uses is defined here in language you
  can repeat.
- The four power sections are the 10 likely Q&A, the 10 questions to ask back, the acronym table, and the
  red-flags list. Lead with honesty where things are half-built — it reads as command, not weakness.
- Three facts win most of the room: it's single-host (vertical scaling), the relevance AI is the main
  fragility, and the high-stakes scores (materiality, catalyst magnitude) are rule-based, not AI.
- The phrase "laid-in but dormant" is your friend for multi-tenancy, the cost ledger, and the
  registry-driven ingest path — all built, not yet live.
- Likely probe: *"single point of failure?"* — yes, one machine; mitigated by watchdog, restart policies,
  and nightly off-site backups; full redundancy is a known future task.
- Likely probe: *"how do you control AI cost and hallucination?"* — free local model for the high-volume
  job, paid models only for polished writing; grounded-or-silent + rule-based scores + 70% calibration on
  forecasts.

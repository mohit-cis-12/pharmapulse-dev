# Workflows, Skills, Chat/Agent & Entities

> As of 2026-06-18. Part of the PharmaPulse CI Platform Architecture handbook.

## In one paragraph (plain English)

This is the "do something useful with the intelligence" layer of the platform. By the time news has been scraped, scored, and tagged (earlier chapters), this layer turns it into things a human actually uses: **Workflows** are recurring email/Slack digests you set up once and forget ("send me a MASH roundup every weekday at 7am"); **Skills** are packaged analyst tasks that take one news item and produce the firm's exact branded `.docx` alert (e.g. an earnings alert formatted in the house style for Boehringer Ingelheim); the **Chat / Search Assistant** answers plain-English questions about the archive and shows you which articles its answer came from; and the **Entity knowledge base** is the platform's memory of every company, drug, and molecule it has ever seen — what's been said about them, and durable facts the team has confirmed. Surrounding these are smaller collaboration tools: **Debrief** (teach the system from a finished alert), **Deals** (a licensing/M&A tracker), **Collections** (shareable decks of articles), and **Comments** (notes and @-mentions on an article).

## Why it exists

The raw pipeline produces a firehose of scored articles. That is not a product — a director does not want to scroll a list. They want: (1) the relevant stuff pushed to them on a schedule, (2) a finished, on-brand deliverable they can forward to a client without re-typing it, (3) the ability to ask a question and get a cited answer instead of reading 200 articles, and (4) a coherent picture of each competitor that gets smarter over time. This layer is what makes the platform feel like an analyst team rather than a news reader.

## How it works, step by step

There are four mostly-independent flows here. Below is each one.

### A. Workflows (scheduled & event digests)

```
  Celery beat (every 15 min)
        │
        ▼
  tick_workflows()  ──► finds workflows whose HH:MM is "due"
        │
        ▼  (per due workflow)
  run_workflow(db, wf)
        │
        ├─ action="digest"        → select_articles(scope) → build_digest() → Alert
        └─ action="intel_digest"  → build_intel_digest()  (signals + catalysts) → Alert
        │
        ▼
  delivery.mode == "review"     → Alert sits in the review queue (default, safe)
  delivery.mode == "auto_send"  → send_email() and/or send_slack() immediately
```

1. A scheduler heartbeat called **`tick_workflows`** runs **every 15 minutes** (Celery beat entry `workflows-tick-every-15-min`, `crontab(minute="*/15")` in [celery_app.py](pharma_ci/workers/celery_app.py)). Celery beat is the platform's cron-like timer; a "Celery task" is a job run by a background worker.
2. `tick_workflows` loads every enabled `schedule` workflow and calls `_is_due(wf, now)` ([workflow_tasks.py](pharma_ci/workers/workflow_tasks.py)). A workflow is due if the current time is past its `HH:MM`, the weekday matches (for weekly), and it hasn't already run since that scheduled moment (`last_run_at` guards against double-sends). Times are stored and evaluated in **UTC**.
3. For each due workflow it enqueues `run_workflow_task.delay(id)`, which calls **`run_workflow`** in [workflows_runtime.py](pharma_ci/app/workflows_runtime.py) — the single digest engine for the whole platform.
4. For a normal `digest`, `select_articles(scope, owner_user_id)` runs a database query honoring the workflow's **scope**: `window_hours` (default 24), `min_priority`, `event_types`, `indications`, and `watchlist` (restrict to entities the owner follows). `build_digest` buckets the results into sections (Regulatory, Clinical, Competitor Moves, Market Access, plus an "Other Watchlist Items" fallback) and renders an HTML + plain-text email.
5. For an `intel_digest`, `build_intel_digest` instead pulls recent **Signals** ("what changed") and upcoming **Catalysts** ("what's coming") from the Tier-2 intelligence tables — answering the two questions a plain news roundup can't.
6. The result becomes an **Alert** row. If `delivery.mode == "review"` (the default) it lands in the review queue for a human to approve. If `auto_send`, it emails the recipients and/or posts to Slack right away. Either way a **`WorkflowRun`** row is recorded (status `ok` / `empty` / `error`, item count, detail) — the in-app run history.
7. There is a second trigger type: `trigger_type="event"`. When an article finishes enrichment, the enrichment worker calls **`fire_event_workflows(db, article_id)`** ([enrich_tasks.py](pharma_ci/workers/enrich_tasks.py) line ~400). Any enabled event workflow whose scope matches that one article fires a single-item, real-time alert immediately.

> The old hardcoded 07:00 newsletter no longer exists as special code — it is now just a seeded "Daily CI Digest" `Workflow` running through this same engine.

### B. Skills (branded analyst output)

A **skill** is a self-contained folder under [skills/](skills/) (mounted read-only in the container at `/app/skills`). Each skill bundles four things, documented at the top of [skills_runtime.py](pharma_ci/app/skills_runtime.py):

- `SKILL.md` — YAML frontmatter (`name`, `description`, `indications`) plus the analyst instructions: the section structure, the voice, and the **closed-corpus rule** (only use approved background, never the open web).
- `references/companies/*.md` — the **closed corpus**: hand-built background profiles for ~37 companies, with an `_index.md` mapping each company to its aliases/assets for matching.
- `scripts/build_alert.py` — the skill's own renderer: takes a JSON spec and produces the branded `.docx` (pure Python standard library, run as a subprocess).
- `templates/ci-alert-template.docx` — the house Word template the output is cloned from.

The flow (`run_skill` in [skills_runtime.py](pharma_ci/app/skills_runtime.py)):

```
  article / pasted text
        │
        ▼
  match_company_profile()  ── pick the corpus profile whose aliases hit the text
   (or live_background()   ── P5-A: assemble background from the entity graph)
        │
        ▼
  system prompt = SKILL.md instructions + background + OUTPUT CONTRACT (JSON schema)
        │
        ▼
  alert LLM (resolve_profile("alert"))  ──► JSON "build spec"
        │
        ▼
  normalize_spec()  ── coerce any malformed LLM output into a safe shape
        │
        ▼
  build_alert.py (subprocess, 60s timeout)  ──► branded .docx bytes
        │
        ▼
  SkillResult {headline, text, docx_bytes, company, ...}
```

1. The text is matched against each company's aliases (`_index.md`) to pull the right background profile. If nothing matches, the skill flags missing facts with the literal token `[[NEEDS SOURCE: …]]` rather than inventing.
2. A system prompt is assembled: the skill's instructions + the matched background + a strict **OUTPUT CONTRACT** (`_SPEC_SCHEMA`) telling the model to return one JSON object describing sections, blocks, runs, tables, and references.
3. The **alert LLM** is called via the shared `_chat_json` path so it uses the configured alert model profile (works across OpenAI / Anthropic / DeepSeek / Gemini / Ollama).
4. `normalize_spec` defensively coerces the JSON into a valid shape — the renderer hard-indexes fields, so one malformed block would otherwise abort the whole document.
5. `_render_docx` writes the spec to a temp file and runs the skill's own `build_alert.py` as a subprocess (60-second timeout) to produce the branded `.docx`.
6. A plain-text flattening (`spec_to_text`) is also produced for the email/Slack/review body.

Skills run two ways: **automatically** during enrichment — `route_skill` ([skills_runtime.py](pharma_ci/app/skills_runtime.py)) scores each skill and, if one clears the confidence floor, the enrichment worker calls `run_and_store` to attach a branded alert to the article; and **manually** — a reviewer picks a skill from a dropdown (`POST /articles/{id}/alert/skill`) or pastes raw text into the Summarize tab (`POST /skills/{id}/run`), which returns the `.docx` inline as base64.

### C. Chat / Search Assistant (RAG)

**RAG** = Retrieval-Augmented Generation: instead of letting the model answer from its own memory, you first *retrieve* the most relevant real documents, then ask the model to answer *using only those*, with citations. The whole pipeline is in [rag.py](pharma_ci/app/rag.py), called by `POST /chat` ([chat.py](pharma_ci/app/api/chat.py)).

```
  question
    │
    ▼
  _plan()  ── classify: is this "count" / "list" / "narrative"?
    │
    ├─ count/list with a concrete filter → _structured_answer() straight from the DB
    │
    └─ narrative →
         embed_text(question) → pgvector cosine top-30 (_retrieve)
              │  (no embeddings? → _retrieve_keyword full-text fallback)
              ▼
         _rerank()  ── 0.7·similarity + 0.15·recency + 0.15·priority → top-12
              ▼
         _build_context()  ── numbered [1]…[12] source block
              ▼
         LLM answers using ONLY those sources, citing [N]
              ▼
         {answer, sources[], model}  → logged to chatbot_conversations
```

1. **Plan step (light agentic):** `_plan` asks the LLM to classify the question. A "how many…" / "which…" question with a concrete filter is answered directly from structured columns by `_structured_answer` — no generation, just a precise count + recent examples. This is why "how many MASH approvals this year?" returns an exact number.
2. **Retrieval:** the question is embedded into a vector and matched against article embeddings using **pgvector** cosine distance (top 30). If the configured provider has no embeddings API (e.g. DeepSeek), it falls back to **Postgres full-text search** so the assistant still works lexically.
3. **Rerank:** candidates are re-scored 70% semantic similarity, 15% recency (decaying over ~60 days), 15% CI priority — so newer, high-impact items float up. Top 12 are kept.
4. **Answer:** the 12 sources are formatted into a numbered context block and the LLM is told to answer **using only those sources, citing `[N]`**, and to say so plainly if the answer isn't there.
5. Every exchange is logged to **`chatbot_conversations`** ([chatbot.py](pharma_ci/app/models/chatbot.py)) with the cited sources — the same audit discipline used for alerts.
6. The whole thing is **tenant-scoped**: `visible` (the caller's entitled indications) is threaded into every query, so a customer can only ever cite content they're entitled to.

### D. Entities & the knowledge base

The enrichment step already extracts companies, drugs, molecules, indications, etc. [entities.py](pharma_ci/app/entities.py) persists them as `article_entities` rows and **normalizes** them through the `entity_aliases` table so "Lilly", "Eli Lilly and Company" and "LLY" all collapse to one canonical name (without this, counts and joins fragment). The Entities API ([entities.py](pharma_ci/app/api/entities.py)) then aggregates these into competitor/asset pages: ranked entity lists, a per-entity detail (recent news, event-type/indication breakdown, aliases, intel), an **asset profile** (trials + catalysts + same-mechanism rivals), a **battlecard** (an AI-written competitor one-pager), and a **merge** tool to unify fragmented names.

The knowledge base *learns* via the **Final-Alert Debrief** loop: paste a finished, client-shared alert → `extract_intel` ([entity_intel.py](pharma_ci/app/entity_intel.py)) asks the LLM for durable per-entity facts → a human reviews/edits them → `save_items` stores them as **`EntityIntel`** rows. Those facts then surface on the entity pages *and* are fed back (`intel_context`) into future battlecard / skill / summary generation as "verified internal notes — trust these." This is the platform getting smarter from its own output.

## Key components & files

| Component | What it does | Where it lives (file) |
|---|---|---|
| Workflow / WorkflowRun models | The saved automation recipe (trigger + scope + action + delivery) and its run history | [models/workflow.py](pharma_ci/app/models/workflow.py) |
| Workflow runtime | The single digest engine: `select_articles`, `build_digest`, `build_intel_digest`, `run_workflow`, `fire_event_workflows` | [workflows_runtime.py](pharma_ci/app/workflows_runtime.py) |
| Workflows API | CRUD + "run now" for workflows (manage requires `config.workflows` permission) | [app/api/workflows.py](pharma_ci/app/api/workflows.py) |
| Workflow scheduler | `tick_workflows` (every 15 min) finds due workflows; `run_workflow_task` executes one | [workers/workflow_tasks.py](pharma_ci/workers/workflow_tasks.py) |
| Skills runtime | Loads skills, routes them (`route_skill`), runs them (`run_skill`), normalizes the LLM spec, renders the `.docx` | [skills_runtime.py](pharma_ci/app/skills_runtime.py) |
| Skill routing table | Curated `event_type` + distinctive-keyword map deciding which skill owns which category | [skill_routing.py](pharma_ci/app/skill_routing.py) |
| Skill alert orchestration | `run_and_store` — run a skill, store text on `article_alert_outputs` + `.docx` in MinIO | [skill_alerts.py](pharma_ci/app/skill_alerts.py) |
| Skill bundles | The six MASH skills (earnings, regulatory, pipeline, partnerships, guidelines, market access) with corpus + template + renderer | [skills/](skills/) |
| Cloud-skills intake | Drop-folder for raw skill files to be converted into platform skills | [cloud-skills/](cloud-skills/) |
| Article-alert / skill API | Manual skill trigger on an article and on pasted text; `.docx` download | [app/api/article_alerts.py](pharma_ci/app/api/article_alerts.py) |
| Chat API | `POST /chat` — calls RAG, logs the exchange, returns cited sources | [app/api/chat.py](pharma_ci/app/api/chat.py) |
| RAG pipeline | Plan → embed/retrieve → rerank → numbered-source answer with `[N]` citations | [rag.py](pharma_ci/app/rag.py) |
| Chatbot model | One row per Q/A, with sources cited — auditability | [models/chatbot.py](pharma_ci/app/models/chatbot.py) |
| Entity persistence | Writes `article_entities`, normalizes aliases to canonical names | [entities.py](pharma_ci/app/entities.py) |
| Entity intel | Debrief extract/save + `intel_context` feedback into generation | [entity_intel.py](pharma_ci/app/entity_intel.py) |
| EntityIntel model | Durable per-entity facts (company/product/molecule) with provenance | [models/entity_intel.py](pharma_ci/app/models/entity_intel.py) |
| Entities API | Entity lists, detail, asset profile, battlecard, merge | [app/api/entities.py](pharma_ci/app/api/entities.py) |
| Debrief API | Analyze a finished alert → propose intel → save approved facts | [app/api/debrief.py](pharma_ci/app/api/debrief.py) |
| Deals API | Licensing/M&A tracker (event_type OR deal-keyword match) | [app/api/deals.py](pharma_ci/app/api/deals.py) |
| Collections API | Saved decks of articles + public read-only share token | [app/api/collections.py](pharma_ci/app/api/collections.py) |
| Comments API | Per-article comments with @email-mention assignment | [app/api/comments.py](pharma_ci/app/api/comments.py) |
| Collaboration models | `ArticleComment`, `Collection`, `CollectionItem` | [models/collab.py](pharma_ci/app/models/collab.py) |
| Workflows UI | Create/edit/run/pause workflows; scope + schedule + delivery form | [workflows/WorkflowsApp.tsx](src/workflows/WorkflowsApp.tsx) |
| Search Assistant UI | The chat transcript with cited sources | [pipeline/views/ChatView.tsx](src/pipeline/views/ChatView.tsx) |
| Entities UI | Browse/follow entities, battlecards, asset profiles, watchlist, collections | [entities/EntitiesApp.tsx](src/entities/EntitiesApp.tsx) |
| Debrief UI | Paste an alert, review extracted intel, save | [debrief/DebriefPanel.tsx](src/debrief/DebriefPanel.tsx) |
| Summarize hub | Synthesis output with print/email/copy/.docx export and a Q&A side-chat | [components/SummaryOutput.tsx](src/components/SummaryOutput.tsx) |
| Skill output panel | Shows a skill run's flattened text + one-click branded `.docx` download | [components/SkillOutput.tsx](src/components/SkillOutput.tsx) |
| Client-side DOCX export | Builds the branded MASH CI Alert `.docx` (and Print HTML) from markdown in the browser | [services/docxExport.ts](src/services/docxExport.ts) |

## Key concepts & terms

- **Workflow** — a saved recipe: *when* to run (schedule or event), *what* to include (scope), *what* to make (digest or intel_digest), and *where* it goes (email/Slack, review-first or auto-send).
- **Scope** — the filter that selects articles for a digest: `window_hours`, `min_priority`, `event_types`, `indications`, `watchlist`.
- **Review-first vs auto-send** — review-first parks the output in the review queue for human approval (default, safe); auto-send emails/Slacks it immediately.
- **Skill** — a packaged analyst task = instructions + closed-corpus background + house `.docx` template + its own renderer. Produces a branded deliverable from one news item.
- **Closed corpus** — the curated, approved background the skill is *only* allowed to use; the open internet is forbidden. Missing facts are flagged `[[NEEDS SOURCE: …]]`.
- **Build spec** — the JSON the LLM returns describing the alert (sections / blocks / runs / tables / references); `build_alert.py` turns it into the `.docx`.
- **Routing** — auto-deciding which skill fires for an article: `route_skill` scores `event_type + distinctive keywords` and must clear a confidence floor (`_ROUTE_MIN_SCORE = 2`) or it fires nothing.
- **RAG (Retrieval-Augmented Generation)** — answer from retrieved real documents, not the model's memory, with `[N]` citations back to those documents.
- **pgvector / embedding** — an "embedding" is a numeric fingerprint of text; pgvector is the Postgres extension that finds the closest fingerprints (semantic search).
- **Rerank** — re-ordering retrieved candidates by similarity + recency + priority so the best evidence is used.
- **Entity** — a company, product/brand, molecule, or regulator the platform tracks.
- **Normalization / alias** — collapsing name variants ("Lilly"/"LLY") to one canonical entity so counts don't fragment.
- **EntityIntel** — durable, human-approved facts about an entity, accumulated from finished alerts via Debrief.
- **Battlecard** — an AI-generated competitor one-pager built strictly from that entity's coverage + background.
- **Catalyst / Signal** — Tier-2 intelligence: a Catalyst is an upcoming dated event ("what's coming"); a Signal is a detected change ("what changed").

## How it connects to the rest of the platform

- **Upstream (feeds this layer):** the scraping + enrichment pipeline (earlier chapters) produces `Article`, `ArticleAIAnalysis` (event_type, priority, summary, indications), `ArticleEntity`, and `ArticleEmbedding`. Everything here reads those. The Tier-2 landscape (ClinicalTrials.gov spine), `Catalyst`, and `Signal` tables feed the intel digest and the asset-profile / battlecard / latest-signal endpoints.
- **Skills ↔ Alerts/Review queue:** `run_and_store` writes to `article_alert_outputs` and parks an `Alert` in the **review queue** (the Alerts/Review subsystem). The branded `.docx` goes to **MinIO** object storage.
- **Workflows ↔ delivery:** uses `email_sender.send_email` / `slack_sender.send_slack` (the notification subsystem) and the same `Alert` review queue.
- **Entitlements / scope gateway:** Chat, Deals, Entities are all tenant-scoped via `get_visible_indications` + `scope_clause` — they can only surface entitled content.
- **The learning loop:** Debrief → `EntityIntel` → fed back into Skills, Battlecards, and the Summarize path via `intel_context` / `live_background`. This closes the loop between *output produced* and *future output quality*.
- **Frontend:** these are distinct app surfaces — Workflows, Search Assistant (chat), Competitors & Assets (entities), the Summarize/Analysis hub, and the Debrief panel.

## Current state, gotchas & risks

- **Two DOCX renderers exist, and they differ.** Server-side skills render via each skill's own `scripts/build_alert.py` (Boehringer house template, e.g. teal masthead, Summary→Insights→Details→Key Q&A). The browser ([docxExport.ts](src/services/docxExport.ts)) has a *separate* renderer branded **"MASH CI Alert"** used by the Summarize hub's "Create Alert Ready File" button. They are independent code paths with different branding constants — a change to one does not change the other.
- **Skill routing is deliberately conservative.** `route_skill` returns `None` below a score of 2, so a weak guess never mis-frames an auto-alert. The trade-off: some articles get no auto-skill and fall back to a plain template alert. The curated [skill_routing.py](pharma_ci/app/skill_routing.py) table must be updated whenever a new skill is added, or it falls back to fuzzier description-mined keywords.
- **The corpus is frozen and MASH-centric.** All six shipped skills are MASH-family; their company profiles are hand-built from "the 6 monthly MASH Email Alerts (Dec 2025 - May 2026)." A "P5-A" genericization path (`live_background`, `live_graph_context` feature flag) can assemble background live from the entity graph instead of a frozen corpus, but **it is gated behind a feature flag** — by default the closed-corpus path runs. Onboarding a new indication (e.g. the recent BC_HRP work) without that flag means building a new corpus.
- **`build_alert.py` runs as a subprocess with a 60s timeout.** If it crashes or times out, the skill returns no `.docx` (the text still comes back). Storage failures to MinIO are swallowed by design ("storage must never break alert generation") — you can get an alert with no downloadable `.docx`.
- **RAG quality depends on embeddings.** With a provider that has no embeddings API (per the memory notes, the platform switched to DeepSeek), the assistant silently degrades to lexical full-text search — still cited, but less semantically smart. Worth confirming which provider is live before demoing semantic recall.
- **RAG is single-turn.** Each question is answered independently; there is no conversation memory and no multi-step agent (LangGraph is "deliberately deferred"). The only "agentic" move is the count/list planner.
- **Workflow scheduling granularity is 15 min.** A workflow set for 07:00 fires at the first tick at/after 07:00 — i.e. anywhere up to ~07:14. Times are UTC only; the UI labels everything "UTC" but a non-technical user may expect local time.
- **`_is_due` double-fire guard relies on `last_run_at`.** If the beat worker is down across a scheduled time, the workflow fires on the next tick after it recovers (catch-up), not at the exact minute.
- **Entity hygiene is best-effort.** Junk entities (US states as "companies", "placebo"/"N/A" as assets) are filtered by a hardcoded denylist and hidden behind a "Show unreviewed" toggle; non-commercial orgs (NIH, NHS, banks) are filtered heuristically. These are pragmatic lists, not exhaustive.
- **Comments/Collections have light auth.** `article_id` in collab tables is a *logical* reference with no enforced foreign key (because `articles` is a TimescaleDB hypertable). A Collection's `share_token` gives **public, no-auth** read access to that deck — fine by design, but worth knowing it's an unguessable-URL model, not access-controlled.
- **The "Source Integrity Verified / Zero-Inference / Temp: 0.1" badges in [SummaryOutput.tsx](src/components/SummaryOutput.tsx) are decorative UI**, not live telemetry — they're hardcoded strings.

## What to know for the tech meeting

- **"Workflows are the automation layer — schedule-and-forget digests. There's one digest engine; even the old 7am newsletter is now just a seeded workflow."** Likely question: *granularity?* — every 15 min, UTC.
- **"A skill is a packaged analyst: it takes one news item plus approved background and produces our exact branded `.docx`."** Likely question: *how do you stop hallucination?* — closed-corpus rule + `[[NEEDS SOURCE]]` flagging + a strict JSON output contract + a deterministic renderer.
- **"Skills fire two ways: auto-routed during enrichment, or picked manually."** Likely question: *what if routing is wrong?* — it errs toward firing nothing below a confidence floor; manual override always available.
- **"The Search Assistant is RAG — it answers only from retrieved articles and cites every claim, and every Q/A is logged."** Likely question: *embeddings vs keyword?* — pgvector semantic with a full-text fallback when the provider has no embeddings API.
- **"Count/list questions are answered straight from the structured database, not generated — so 'how many approvals this year' is exact."**
- **"The entity knowledge base normalizes name variants to one canonical entity, and it *learns*: Debrief turns a finished alert into durable facts that improve future output."** This is the platform's compounding-value story.
- **"Everything customer-facing here is tenant-scoped through the entitlements gateway."** Good security talking point.
- **Honest caveats to volunteer:** the shipped corpus is MASH-only and frozen (generic live-graph path exists but is flag-gated); there are two separate DOCX renderers; RAG is single-turn. Raising these first signals you understand the system's edges.
- **Likely challenge: "Is the live-graph / generic-skill path actually wired up?"** — Answer honestly: the code exists (`live_background`, `_build_background`) and is gated behind the `live_graph_context` feature flag; default is closed-corpus.

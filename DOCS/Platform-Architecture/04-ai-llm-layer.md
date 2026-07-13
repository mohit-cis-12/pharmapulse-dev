# The AI / LLM Layer

> As of 2026-06-18. Part of the PharmaPulse CI Platform Architecture handbook.

## In one paragraph (plain English)

This is the part of the platform that "thinks" — every place where we hand text to an
**LLM** (Large Language Model, the kind of AI that reads and writes English, like ChatGPT or
Claude) and ask it a question. It decides whether a news article is worth keeping, writes the
structured summary you see on each article, drafts the alerts and the morning brief, answers
chat questions about the archive, and powers the "Summarize" tools. Crucially, the platform
doesn't hard-wire one AI vendor. It has a small set of named "profiles" (think of them as job
roles — one role for cheap high-volume reading, one for high-quality writing), and an admin can
point each role at a different AI provider (OpenAI, Anthropic/Claude, Google Gemini, DeepSeek, or
a free local model) from a settings page, with no code change and no restart.

## Why it exists

A competitive-intelligence (**CI** — keeping watch on rival drug companies) platform lives or dies
on two opposite needs:

1. **Volume is huge and must be cheap.** Every single scraped article has to be read by AI to
   decide "is this even relevant?" and to extract the facts. If that ran on an expensive model,
   the bill would explode as we add more therapeutic areas to track.
2. **The finished output must be high quality.** The alert a human analyst sends to leadership,
   or the "So What?" brief, has to read well and be accurate. That justifies a premium model.

The AI layer solves this by **separating those jobs into independently-configured profiles** so
each runs on the right-cost model, and by **degrading gracefully** — if no AI key is configured or
a call fails, the pipeline keeps running on simple heuristic fallbacks instead of crashing.

It also exists to **keep API keys off the user's browser**. The old design called the AI vendor
directly from the web page with a key baked into the JavaScript, which exposed that key to every
user. Now the browser sends the prompt to our server, and the server makes the AI call with a
server-held key.

## How it works, step by step

### A. The core idea: profiles, providers, and where keys live

The active AI configuration is stored as **rows in the `ai_model_configs` database table** (one
row per profile). Each row says: which **provider**, which **model name**, an optional **api_key**,
and an optional **endpoint** (custom URL, used mostly for local models). The model class is
[AIModelConfig](pharma_ci/app/models/ai_config.py).

There are three named profiles (defined in [llm.py](pharma_ci/app/llm.py)):

| Profile | Job | Default provider/model |
|---|---|---|
| `collation` | Relevance gate + per-article enrichment (runs on **every** article — must be cheap) | `ollama` / `gemma3:4b` (free, local) |
| `alert` | **All generation**: alerts, the Summarize hub, the morning brief, battlecards, "So What?" synthesis, the chat agent, forecasts | `openai` / `gpt-4o-mini` |
| `scrape` | The LLM-extraction fallback used by the news scraper to read a page and find article links | `openai` / `gpt-4o-mini` |

Five providers are wired: **`openai`**, **`ollama`** (a free model running on a local PC, no key
needed), **`anthropic`** (Claude), **`gemini`** (Google), and **`deepseek`**. The valid set lives in
`VALID_PROVIDERS` in [schemas/ai_config.py](pharma_ci/app/schemas/ai_config.py).

**Blank `api_key` means "use the environment key."** If a profile's row has no key, the code falls
back to the matching key from the container's environment variables — `OPENAI_API_KEY`,
`ANTHROPIC_API_KEY`, `GEMINI_API_KEY`, `DEEPSEEK_API_KEY` (see `_effective_key` in
[llm.py](pharma_ci/app/llm.py) and the defaults in [config.py](pharma_ci/app/config.py)). Those
keys live in the backend container's `.env` — never in the browser. Ollama needs no key at all.

**When a profile has no DB row, env-driven defaults apply** (`_profile_defaults`), so the system
runs unconfigured.

```
                 resolve_profile("collation")
                          |
        +-----------------+------------------+
        |                                    |
  row in ai_model_configs?            no row found
        |                                    |
   use the row's                      use env defaults
 provider/model/key                 (config.settings.*)
        |                                    |
        +-----------------+------------------+
                          |
                  _profile_enabled()?  --- no --> heuristic fallback
                          |  yes
                       _chat() --> provider SDK (OpenAI / Anthropic / Gemini / Ollama / DeepSeek)
```

`resolve_profile()` does a tiny single-row database read **on every call**. That is deliberate: a
change saved on the AI Settings page takes effect on the very next article or alert with **no worker
restart**.

### B. The two-stage reading pipeline (collation profile)

When the scraper brings in an article, the enrichment worker
([workers/enrich_tasks.py](pharma_ci/workers/enrich_tasks.py)) calls into
[llm.py](pharma_ci/app/llm.py):

1. **`relevance_gate(title, body)`** — a cheap yes/no. The model is shown the `RELEVANCE_CRITERIA`
   prompt (which lists the tracked therapeutic areas, e.g. MASH, AUD, ALD, and explicitly tells it
   to reject stock-price/earnings/lifestyle fluff) and returns
   `{"relevant": true/false, "reason": "..."}`. The list of tracked areas is **injected at call
   time** from the indication registry, so onboarding a new indication needs no prompt edit.
2. **`enrich(title, body)`** — the deep read. The model returns one big JSON object with ~22 fields:
   `headline`, `summary`, `key_facts`, `event_type`, `companies`, `products`, `molecules`,
   `indications`, `regulatory_body`, `trial_ids`, `trial_phase`, `priority_score`,
   `competitive_implications`, `recommended_action`, `confidence_score`, and so on (the full list is
   `_ENRICH_KEYS`). This is what populates the structured article card.

Both run on the **collation** profile (cheap, high-volume). If the profile is unusable or the call
throws, `_fallback_relevance` / `_fallback_enrich` return safe stubs so the pipeline never stops.

### C. The generation path (alert profile)

Everything that *writes* polished output goes through **`run_template(system_prompt, body)`** on the
**alert** profile. The same one function powers many surfaces:

- **Trigger-Alert** and the **humanizer** ([api/article_alerts.py](pharma_ci/app/api/article_alerts.py)).
- The browser **Summarize hub / humanizer / document Q&A**, via the
  [/generate](pharma_ci/app/api/generate.py) endpoint.
- The grounded **"So What?" synthesis brief** ([synthesis.py](pharma_ci/app/synthesis.py)).
- The **chat assistant** over the archive ([rag.py](pharma_ci/app/rag.py)).
- The **morning brief** narrative ([api/brief.py](pharma_ci/app/api/brief.py)) and
  **battlecards** ([api/entities.py](pharma_ci/app/api/entities.py)).
- **Forecasts / foresight** ([prediction.py](pharma_ci/app/prediction.py),
  [foresight.py](pharma_ci/app/foresight.py)) and **catalyst / entity extraction**
  ([catalyst_extract.py](pharma_ci/app/catalyst_extract.py),
  [entity_intel.py](pharma_ci/app/entity_intel.py)), via the JSON helper `classify_json`.

`classify_json()` is the JSON-returning sibling of `run_template`, used by agentic features that need
a structured object back rather than prose.

### D. Embeddings + RAG (grounding the chat)

**RAG** = Retrieval-Augmented Generation: instead of letting the AI answer from memory (where it can
make things up), we first *retrieve* the most relevant real articles from our own archive, hand them
to the model as numbered SOURCES, and force it to **cite every claim with `[N]`**. The system prompt
in [rag.py](pharma_ci/app/rag.py) says "answer using ONLY the numbered SOURCES — never outside
knowledge."

How retrieval finds the right articles:

1. **`embed_text()`** ([embeddings.py](pharma_ci/app/embeddings.py)) turns the question into a vector
   (a list of 1024 numbers capturing its meaning) using OpenAI's `text-embedding-3-small`.
2. We compare that vector against stored article vectors using **pgvector** (a Postgres extension for
   vector math) and pick the closest matches by **cosine distance** (a meaning-similarity score).
3. A lightweight **rerank** blends similarity (0.7) + recency (0.15) + CI priority (0.15) so fresh,
   high-impact items float up.
4. The top ~12 become the numbered context; the model answers with citations.

There is a deliberate **fallback when embeddings are unavailable**: DeepSeek and some other providers
have no embeddings API, so `_retrieve_keyword` switches to Postgres full-text keyword search — the
assistant still answers with cited sources, just lexically instead of semantically.

One more agentic trick: for "how many…" / "list…" questions, `_plan()` asks the LLM to classify the
question into a structured query, and `_structured_answer()` answers it **straight from the database**
(an exact count) rather than guessing from text.

### E. Cost metering (the ledger)

[llm_metering.py](pharma_ci/app/llm_metering.py) defines `record_llm_usage()`, which appends one row
per LLM call to the **`llm_usage`** table ([models/llm_usage.py](pharma_ci/app/models/llm_usage.py)),
tagged by `workload` (e.g. `enrich`, `brief`), token counts, and an estimated USD cost from a small
price table. It is **best-effort by design**: a metering failure must never break the work it
measures. See the important caveat in *Gotchas* — this ledger is built but not yet wired to live
calls; today's Costs dashboard reads tokens from a different place.

## Key components & files

| Component | What it does | Where it lives (file) |
|---|---|---|
| LLM facade | Profile resolution, provider-agnostic `_chat`, relevance gate, enrichment, `run_template`, `classify_json`, all heuristic fallbacks | [llm.py](pharma_ci/app/llm.py) |
| AI config model | The `ai_model_configs` table (one row per profile) | [models/ai_config.py](pharma_ci/app/models/ai_config.py) |
| AI Settings API | GET/PUT to read & change each profile's provider/model/key | [api/ai_settings.py](pharma_ci/app/api/ai_settings.py) |
| AI Settings UI | Admin page to pick provider + model per profile | [news/AiModelsSettings.tsx](src/news/AiModelsSettings.tsx) |
| Generate endpoint | Server-side chat for browser features (keeps keys off the client) | [api/generate.py](pharma_ci/app/api/generate.py) |
| Browser AI helpers | Summarize / humanize / doc-Q&A; build prompts client-side, call `/generate` | [services/gemini.ts](src/services/gemini.ts) |
| RAG pipeline | Embed → pgvector retrieve → rerank → cited answer; keyword + structured fallbacks | [rag.py](pharma_ci/app/rag.py) |
| Embeddings | `text-embedding-3-small` at 1024 dims; graceful `None` on failure | [embeddings.py](pharma_ci/app/embeddings.py) |
| "So What?" synthesis | Grounded brief (Key Developments / Implications / Actions) with `[N]` citations | [synthesis.py](pharma_ci/app/synthesis.py) + [api/synthesis.py](pharma_ci/app/api/synthesis.py) |
| MoA classifier | Curated (NOT LLM) mechanism-of-action map for the landscape view | [moa.py](pharma_ci/app/moa.py) |
| Cost metering | `record_llm_usage` + `estimate_cost` price table | [llm_metering.py](pharma_ci/app/llm_metering.py) |
| Usage ledger model | The `llm_usage` table (hypertable-ready composite PK) | [models/llm_usage.py](pharma_ci/app/models/llm_usage.py) |
| Ledger DDL | Creates `llm_usage` + indexes | [scripts/create_llm_usage_table.py](pharma_ci/scripts/create_llm_usage_table.py) |
| Hypertable conversion | Converts `llm_usage` to TimescaleDB + 365-day retention | [scripts/convert_llm_usage_hypertable.py](pharma_ci/scripts/convert_llm_usage_hypertable.py) |
| Costs API | Aggregates tokens/cost by model & day | [api/analytics.py](pharma_ci/app/api/analytics.py) (the costs endpoint) |
| Costs UI | The spend dashboard | [pipeline/views/CostsView.tsx](src/pipeline/views/CostsView.tsx) |

## Key concepts & terms

- **LLM (Large Language Model)** — the text-reading/writing AI we call out to.
- **Profile** — a named job role (`collation`, `alert`, `scrape`) that maps to one provider + model.
  The key abstraction of this layer.
- **Provider** — the AI vendor/runtime: `openai`, `anthropic` (Claude), `gemini` (Google),
  `deepseek`, or `ollama` (free, local).
- **Collation** — high-volume reading: relevance + enrichment, runs on every article.
- **Enrichment** — the structured JSON analysis extracted from each article.
- **Relevance gate** — the cheap yes/no filter that drops off-topic/finance/lifestyle articles.
- **RAG (Retrieval-Augmented Generation)** — answer only from retrieved real sources, with citations.
- **Embedding** — a numeric vector representing the meaning of text; here 1024 dimensions.
- **pgvector / cosine distance** — Postgres vector storage and the meaning-similarity metric.
- **Grounded / "Grounded or silent"** — the model may use only supplied sources; if there's no
  signal it must say "Insufficient signal" rather than invent.
- **Heuristic fallback** — the simple non-AI behaviour used when no model is configured or a call
  fails (e.g. a length check instead of a relevance verdict).
- **Token** — the unit AI providers bill on (roughly ~4 characters of text); the basis of cost.
- **Hypertable** — a TimescaleDB time-partitioned table, used so the usage ledger can scale + expire.
- **MoA (Mechanism of Action)** — how a drug works; here mapped by a hand-curated table, not AI.

## How it connects to the rest of the platform

- **Upstream (feeds it):** the **data ingestion / scraping** subsystem delivers raw article text;
  the **enrichment worker** ([workers/enrich_tasks.py](pharma_ci/workers/enrich_tasks.py)) calls the
  collation profile. The **indication registry** injects the tracked-areas list into the relevance
  prompt. The **scraper** uses the `scrape` profile for LLM page extraction
  ([crawler/spiders/listing_spider.py](pharma_ci/crawler/spiders/listing_spider.py)).
- **Downstream (it feeds):** the enriched JSON populates `article_ai_analysis`, which drives the
  **feed/ranking UI**, the **entities/battlecards** views, the **morning brief**, **alerts**, the
  **"So What?" synthesis**, the **chat assistant**, and **forecasts**. Embeddings populate
  `article_embeddings`, which powers semantic search/RAG and semantic deduplication.
- **Tenant scoping (entitlements):** RAG and synthesis thread a `visible` entitlement filter through
  every retrieval (`scope_clause`) so the assistant only ever cites content the caller is entitled to.
- **Cost/observability:** the **Costs** view (analytics) reports token spend across enrichment +
  alerts.

## Current state, gotchas & risks

- **The Costs dashboard does NOT read the `llm_usage` ledger.** This is the biggest "gotcha." The
  [/analytics costs endpoint](pharma_ci/app/api/analytics.py) sums `tokens_used` from
  `article_ai_analysis` and `article_alert_outputs`. Meanwhile the dedicated `llm_usage` ledger +
  `record_llm_usage()` exist (table, ORM, hypertable migration all built) but are **only invoked in a
  test** ([tests/test_cost_guardrails.py](pharma_ci/tests/test_cost_guardrails.py)) — there is no live
  call site wiring it in yet. So the per-workload/per-indication ledger is half-built infrastructure
  awaiting connection; the visible cost numbers come from the per-row token counts instead.
- **Cost figures are estimates, not bills.** The price table in
  [llm_metering.py](pharma_ci/app/llm_metering.py) only knows a few models (`gpt-4o-mini`, `gpt-4o`,
  `text-embedding-3-small`); any other model falls to a flat default rate. The UI labels them
  "Estimates only," correctly.
- **Defaults assume a local model that may not be running.** The `collation`/`scrape` defaults can
  resolve to Ollama at `host.docker.internal:11434`. If no Ollama is running there, every article
  enrichment silently drops to the heuristic fallback — the pipeline keeps moving but the summaries
  are thin. (See the laptop-migration memory note: a dead local endpoint is exactly this failure
  mode.) The starvation episode in the feed-pipeline memory note also lives partly here.
- **Embeddings are OpenAI-only.** [embeddings.py](pharma_ci/app/embeddings.py) hard-codes the OpenAI
  client and needs `OPENAI_API_KEY` regardless of which provider the chat profiles use. Pick DeepSeek
  for chat and you get **no semantic search** — RAG silently downgrades to keyword search. A
  `voyage_api_key` exists in config but is **not used** by the embeddings code.
- **JSON robustness is real but imperfect.** `_extract_json` tolerantly strips ```` ```json ```` fences
  and slices the first `{`…`}` because local/Anthropic models don't always honor JSON mode;
  `deepseek-reasoner` explicitly can't use `response_format`, so the code asks for JSON in the prompt
  instead. A malformed reply yields `{}` and the relevant fallback kicks in.
- **MoA mapping is curated, not AI.** [moa.py](pharma_ci/app/moa.py) is a hand-maintained dictionary
  of MASH/AUD/ALD assets. It's accurate but **must be updated by hand** when a new asset appears;
  unknown assets fall to "Other / undisclosed" rather than being guessed.
- **Model lists in the UI can drift.** [AiModelsSettings.tsx](src/news/AiModelsSettings.tsx) hard-codes
  curated model menus (e.g. `gpt-5.5`, `claude-opus-4-8`). These are convenience presets; "Custom…"
  lets an admin type any id. The presets are display-only and can fall out of date with what the
  providers actually offer.
- **`humanize_text` runs on the alert profile too**, so humanizing inherits whatever the alert model
  is — worth knowing for cost and tone consistency.

## What to know for the tech meeting

- **"We don't bet on one AI vendor."** Three profiles (collation/alert/scrape), five providers, switch
  any of them from a settings page with no restart — `resolve_profile` re-reads the DB per call.
- **"Cheap reading, premium writing."** Collation defaults to a free local model because it runs on
  every article; alert generation defaults to a cloud model for quality. That split is the cost story.
- **"Keys never touch the browser."** The old design leaked an API key to every user; now the browser
  posts prompts to `/generate` and the server holds the key. Blank key in a profile = use the `.env`
  key.
- **"Our chat doesn't hallucinate, it cites."** RAG retrieves real articles, forces `[N]` citations,
  and says "Insufficient signal" when there's nothing — grounded-or-silent.
- **"It degrades, it doesn't die."** No key or a failed call → heuristic fallbacks keep the pipeline
  running un-keyed.
- Likely question: *"Where does the Costs page get its numbers?"* — Honest answer: from per-article
  `tokens_used` columns, **not** from the `llm_usage` ledger; that ledger is built but not yet wired
  to live calls (only a test writes to it). Good first hardening task.
- Likely question: *"What happens to semantic search if we drop OpenAI?"* — Embeddings are OpenAI-only,
  so RAG falls back to keyword search; full semantic search needs an OpenAI key even on a DeepSeek
  chat profile.
- Likely question: *"Is the mechanism-of-action view AI-generated?"* — No, it's a curated map in
  `moa.py`, chosen for accuracy over coverage; new assets need a manual entry.
- Likely question: *"How do we control spend as we add indications?"* — The tracked-areas list is
  injected per call (no prompt sprawl), collation runs cheap, and the `llm_usage` ledger is designed
  to prove per-indication spend once wired up + converted to a TimescaleDB hypertable with 365-day
  retention.

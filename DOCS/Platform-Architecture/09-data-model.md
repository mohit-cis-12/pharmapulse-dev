# The Data Model (Database Tables & Relationships)
> As of 2026-06-18. Part of the PharmaPulse CI Platform Architecture handbook.

## In one paragraph (plain English)
This chapter is the map of the platform's filing cabinet — the database. Every fact the
system knows lives in one **table** (a spreadsheet-like grid of rows and columns) inside a
single PostgreSQL database. There are roughly 80 tables, grouped by what they hold:
the news articles we scrape, the sources we scrape them from, the AI's read on each
article, the competitive-intelligence layer (catalysts, signals, forecasts, the knowledge
graph), clinical-trial data, the dictionaries that keep names consistent, the alerts we
send, and the users/permissions. If you ever wonder "where does X live?", this is the
answer key. The tables are defined in Python code under
[app/models/](pharma_ci/app/models/), and that code is the single source of truth the
database is built from.

## Why it exists
A competitive-intelligence platform is, underneath the dashboards, a **knowledge base**.
News gets scraped, the AI reads it, analysts curate it, and the product surfaces it — but
none of that means anything unless every step writes its result somewhere durable,
queryable, and consistent. The data model is that durable layer. It is what lets the feed
load instantly (the AI already ran and stored its answer), lets us prove what the AI said
last month (it's a row, not a vanished API response), lets two articles about the same drug
roll up under one canonical name, and lets us bill/meter AI cost. The schema is also where
the platform's **moat** lives: the curated, human-validated event history that competitors
can't copy by scraping.

## How it works, step by step

The model files are plain Python classes (called **ORM models** — Object-Relational
Mapping, a library that maps a Python class to a database table). Here is the lifecycle:

1. **Each model file declares a table.** For example
   [article.py](pharma_ci/app/models/article.py) declares `class Article` →
   the `articles` table, listing every column, its type, and its relationships.
2. **Importing the models registers them.** [models/__init__.py](pharma_ci/app/models/__init__.py)
   imports every model. The side effect is that all tables get registered on a shared
   catalog called `Base.metadata` (defined in [database.py](pharma_ci/app/database.py)).
   Nothing works without this import step — Alembic and the schema builder both read that catalog.
3. **The database is built from that catalog.** On a brand-new database, Alembic migration
   [0001_initial_schema.py](pharma_ci/alembic/versions/0001_initial_schema.py) calls
   `Base.metadata.create_all()` — "make every table I declared" — then does some
   PostgreSQL-specific surgery (extensions, hypertables; see below).
4. **The app talks to the DB through a session.** [database.py](pharma_ci/app/database.py)
   creates one `engine` (the connection pool to Postgres) and a `SessionLocal` factory.
   Every web request gets a fresh session via the `get_db()` dependency, runs its queries,
   and closes it.
5. **The data flows table-to-table.** A scrape writes a `Source` → a `RawDocument` →
   an `Article` → an `ArticleAIAnalysis` → maybe a `Catalyst`/`Signal` → maybe an `Alert`.
   Each arrow is a foreign-key (a column that holds another row's ID).

```
The hottest path — "a piece of news becomes an alert":

 sources ──< raw_documents ──< articles ──1:1── article_ai_analysis ──< alerts ──< email_logs
  (who)        (raw fetch)      (clean text)      (the AI's read)        (draft)    (delivery)
                                    │
                                    ├──< article_entities      (companies/drugs/trials found)
                                    ├──< article_embeddings    (vector for semantic search)
                                    ├──< article_filter_log    (why it passed/failed each gate)
                                    └──< article_feeds         (which indication feed it belongs to)

  "──<" means one-to-many (one source has many documents);  "1:1" means one-to-one.
```

## Key components & files

### Ingestion & Articles (the raw → clean → analyzed pipeline)

| Table | One-line purpose | Key columns & relationships | File |
|---|---|---|---|
| `articles` | The clean, deduplicated news item — the spine of the whole product. | `id`, `url`, `title`, `cleaned_text`, `status`, `event_date`, `feed_key`, `content_type`, `source_id`→`sources`. **TimescaleDB hypertable** on `scraped_at`. | [article.py](pharma_ci/app/models/article.py) |
| `raw_documents` | Every fetched URL before cleaning; heavy HTML lives in S3, only the path is stored here. | `url_hash` (dedup key), `raw_html_path` (S3), `extracted_text`, `extraction_status`. Hypertable on `fetched_at`. | [document.py](pharma_ci/app/models/document.py) |
| `article_entities` | The companies / drugs / trials / people extracted from an article. | `article_id`→`articles`, `entity_type`, `entity_value`, `normalized_value`. | [article.py](pharma_ci/app/models/article.py) |
| `article_filter_log` | An audit row for each of the 3 filter gates (keyword → NER → LLM) an article passes through. | `article_id`, `stage`, `result` (pass/fail), `reason`, `matched_keywords`. | [enrichment.py](pharma_ci/app/models/enrichment.py) |
| `article_feeds` | The **authoritative** record of which indication feed(s) an article belongs to. | `article_id`, `feed_key`, `is_content` (about-ness vs. surfacing-only), `routing_basis`. | [article_feed.py](pharma_ci/app/models/article_feed.py) |

### AI / Enrichment

| Table | One-line purpose | Key columns & relationships | File |
|---|---|---|---|
| `article_ai_analysis` | The LLM's structured read of an article — **one row per article**. | `article_id` (unique), `summary`, `priority`, `materiality` (0-100), `indications`, `companies`, `subject_match`. | [enrichment.py](pharma_ci/app/models/enrichment.py) |
| `article_embeddings` | A 1024-number "fingerprint" of an article for semantic search & dedup. | `embedding` (`Vector(1024)`), `model_name`. Has an **HNSW index** for fast similarity search. | [enrichment.py](pharma_ci/app/models/enrichment.py) |
| `llm_usage` | Cost ledger — **one row per AI call**, with tokens and dollar estimate. | `workload`, `model`, `prompt_tokens`, `est_cost_usd`. Composite PK `(id, created_at)` — **hypertable-ready**. | [llm_usage.py](pharma_ci/app/models/llm_usage.py) |
| `ai_model_configs` | Which AI provider/model each process uses (e.g. cheap local for news, cloud for alerts). | PK `profile` (`collation`/`alert`), `provider`, `model`, `api_key`. | [ai_config.py](pharma_ci/app/models/ai_config.py) |
| `chatbot_conversations` | A log of every Search-Assistant Q&A and the sources it cited. | `question`, `answer`, `sources_cited` (JSON). | [chatbot.py](pharma_ci/app/models/chatbot.py) |

### Sources & Feeds

| Table | One-line purpose | Key columns & relationships | File |
|---|---|---|---|
| `sources` | The registry of every monitored website/API (~1000). | `name`, `url`, `source_type`, `scraping_method`, `status`, `trust_score`, `scrapegraph_config`. | [source.py](pharma_ci/app/models/source.py) |
| `source_crawl_runs` | One row per crawl execution — the source-health history. | `source_id`→`sources`, `status`, `urls_found`/`urls_new`, `error`. Hypertable on `started_at`. | [source.py](pharma_ci/app/models/source.py) |
| `source_feeds` | The many-to-many map of which source supplies which feed (replaces the old 1:1 binding). | `source_id`, `feed_key`, `enabled`. | [source_feed.py](pharma_ci/app/models/source_feed.py) |
| `source_allowlist` | The single global "trusted publishers only" list (drops aggregator copies before AI cost). | `enabled`, `patterns` (JSON). One row, `id=1`. | [source_allowlist.py](pharma_ci/app/models/source_allowlist.py) |
| `feed_filter_configs` | Per-feed tunable knobs: include/exclude keywords, blocked publishers, recency window. | PK `feed_key`, `include_keywords`, `exclude_keywords`, `ai_relevance_enabled`. | [feed_filter.py](pharma_ci/app/models/feed_filter.py) |
| `keyword_rules` | One row per Manage-Keywords table line (the AND-combination of term cells that route articles). | `feed_key`, `terms` (JSON), `priority`, `slug`. | [feed_config.py](pharma_ci/app/models/feed_config.py) |
| `feed_recipients` | Email recipients for a feed's alerts (legacy email-keyed). | `feed_key`, `email`, `hidden` (BCC). | [feed_config.py](pharma_ci/app/models/feed_config.py) |
| `alert_topics` / `feed_alert_criteria` / `feed_competition_groups` / `feed_alert_filters` | The "Key Intelligence Topics × Competition Group" matrix that decides which articles auto-alert. | `feed_key`, `topic_id`, `group_no`, `companies`. | [feed_config.py](pharma_ci/app/models/feed_config.py) |
| `feed_views` / `feed_mutes` | Saved feed "lenses" and the reversible, audited muted shelf (nothing is ever hard-deleted). | `feed_key`, `criteria` (JSON) / `target_kind`, `target_value`. | [feed_view.py](pharma_ci/app/models/feed_view.py) |

### Intelligence: catalysts / events / signals / forecast / graph

| Table | One-line purpose | Key columns & relationships | File |
|---|---|---|---|
| `catalysts` | Dated, forward-looking competitive events for the catalyst calendar (readouts, PDUFA dates). | `event_date`, `catalyst_type`, `company`, `status`, `dedup_key` (unique), `superseded_by`. | [intelligence.py](pharma_ci/app/models/intelligence.py) |
| `signals` | A detected **change** — the unit of the "what changed" feed (new entrant, volume spike, status flip). | `signal_type`, `entity_value`, `score`, `why`, `dedup_key` (unique). | [intelligence.py](pharma_ci/app/models/intelligence.py) |
| `landscape_trials` | One row per tracked ClinicalTrials.gov study — the spine of the competitive landscape. | `nct_id` (unique), `asset`, `moa_class`, `phase`, `status`, `sponsor_norm`. | [intelligence.py](pharma_ci/app/models/intelligence.py) |
| `curated_events` | **The moat** — canonical, deduped events on a per-indication timeline, **human-validated** by analysts. | `event_type`, `asset`, `validation_status`, `validated_by`, `dedup_key`. | [event.py](pharma_ci/app/models/event.py) |
| `kg_nodes` / `kg_edges` | The temporal knowledge graph (who develops/targets/competes-with what, with time bounds). | `node_type`/`key`; `rel_type`, `src_id`/`dst_id`, `t_event`, `t_valid`/`t_invalid` (bi-temporal). | [graph.py](pharma_ci/app/models/graph.py) |
| `forecast_priors` | The citable base-rate facts (phase-success probabilities) the foresight engine anchors on. | `prior_key` (unique), `kind`, `p` (probability/multiplier), `source` (literature→calibrated). | [forecast.py](pharma_ci/app/models/forecast.py) |
| `predictions` | The forecast ledger — every prediction stored so it can be scored later (the credibility engine). | `probability`, `outcome` (1/0), `brier` (accuracy score), `resolution_status`. | [forecast.py](pharma_ci/app/models/forecast.py) |
| `historical_trials` | A broad CT.gov sample used to train/calibrate the outcome model (fights selection bias). | `nct_id`, `phase_rank`, `status`, `condition`. | [forecast.py](pharma_ci/app/models/forecast.py) |
| `entity_intel` | Accumulated background facts per company/asset, harvested from shipped alerts. | `entity_type`, `entity_value`, `fact`, `category`. | [entity_intel.py](pharma_ci/app/models/entity_intel.py) |

### Trials & Investigators

| Table | One-line purpose | Key columns & relationships | File |
|---|---|---|---|
| `trial_versions` / `trial_changes` | Versioned trial snapshots and the graded, interpreted field-level changes between them. | `nct_id`, `version_no`, `snapshot` (JSON) / `field`, `old_value`→`new_value`, `materiality`, `so_what`. | [trial_change.py](pharma_ci/app/models/trial_change.py) |
| `trial_status_history` | Append-on-change status timeline so recruiting→completed flips are detectable. | `nct_id`, `status`, `phase_rank`, `recorded_at`. | [intelligence.py](pharma_ci/app/models/intelligence.py) |
| `trial_investigators` / `investigator_profiles` | Raw CT.gov investigators, and the per-person KOL projection rebuilt from them. | `nct_id`, `name_norm` / `trial_count`, `max_phase_rank`, `centrality`. | [intelligence.py](pharma_ci/app/models/intelligence.py) |
| `trial_indications` | Many-to-many: which indication(s) a trial covers (supersedes the single scalar). | `nct_id`, `indication`, `source`. | [trial_indication.py](pharma_ci/app/models/trial_indication.py) |
| `trial_registry_refs` | Coverage records from non-CT.gov registries (EU CTIS / WHO ICTRP), linked only on explicit cross-ref. | `registry`, `registry_id`, `nct_id` (set when linked), `linked`. | [registry_refs.py](pharma_ci/app/models/registry_refs.py) |

### Ontology / Indications / Config

| Table | One-line purpose | Key columns & relationships | File |
|---|---|---|---|
| `therapy_areas` | The configurable registry of tracked indications (MASH/AUD/ALD/…) — de-hardcodes them. | `key` (unique, the indication tag), `ct_gov_query`, `activity_tier`, `parent_key`, `config_template_key`. | [therapy_area.py](pharma_ci/app/models/therapy_area.py) |
| `ontology_terms` / `_synonyms` / `_relations` / `_xrefs` | Controlled vocabularies that make values comparable ("GLP-1"=="GLP-1 RA"; MASH rolls up to Liver + Cardiometabolic). | `dimension`/`label_norm`; `synonym_norm`; `parent_id`→`child_id` (DAG); `vocab`/`external_id`. | [ontology.py](pharma_ci/app/models/ontology.py) |
| `canonical_entities` / `entity_symbology` / `entity_merges` / `resolution_queue` | Entity-resolution master data: one stable ID per real-world entity + the cross-source ID map + reversible merge log. | `merged_into` (alias-forwarding); `scheme`/`external_id`; merge audit; ambiguous mentions awaiting review. | [resolution.py](pharma_ci/app/models/resolution.py) |
| `config_templates` / `feed_config_overrides` | Config-as-template: a disease-class default + sparse per-feed overrides (`effective = template ⊕ overrides`). | PK `class_key`, `payload` (JSON), `parent_class_key` (DAG) / PK `feed_key`, `payload`. | [config_template.py](pharma_ci/app/models/config_template.py), [feed_config_override.py](pharma_ci/app/models/feed_config_override.py) |
| `config_drafts` | Onboarding's generated-but-not-yet-published config items, awaiting analyst approval. | `indication_key`, `kind`, `payload`, `status` (draft/approved/rejected), `confidence`. | [config_draft.py](pharma_ci/app/models/config_draft.py) |

### Alerts & Delivery

| Table | One-line purpose | Key columns & relationships | File |
|---|---|---|---|
| `alerts` | A generated alert awaiting human review before any send. | `article_id`, `alert_type`, `status` (pending_review→sent), `approved_by`→`users`. | [alert.py](pharma_ci/app/models/alert.py) |
| `article_alert_outputs` | The CI Alert text generated on-demand for an article (Trigger Alert button). | `article_id` (unique), `template_id`, `content`, `docx_object_key` (S3). | [alert.py](pharma_ci/app/models/alert.py) |
| `email_logs` | Delivery + engagement record per alert email. | `alert_id`→`alerts`, `recipient`, `status`, `opens`/`clicks`. | [alert.py](pharma_ci/app/models/alert.py) |
| `review_actions` | What a reviewer did (approve/edit/reject/escalate) on an article/alert. | `article_id`, `alert_id`, `user_id`, `action`. | [alert.py](pharma_ci/app/models/alert.py) |
| `priority_rule_weights` | Tunable weights for the hybrid (rules + LLM) priority score. | `rule_key` (unique), `weight`, `is_active`. | [alert.py](pharma_ci/app/models/alert.py) |
| `alert_rules` / `alert_digest_items` | Unified, tunable alert rules (source + conditions + urgency) and the daily-digest accumulator. | `source`, `conditions` (JSON), `urgency` (immediate/digest), `owner_user_id` (NULL=system) / `candidate_key`, `flushed_at`. | [alert_rules.py](pharma_ci/app/models/alert_rules.py) |
| `email_suppressions` | Addresses we must never email (bounces/unsubscribes). | `email` (unique), `reason`. | [email_suppression.py](pharma_ci/app/models/email_suppression.py) |

### Auth / Tenancy / Audit

| Table | One-line purpose | Key columns & relationships | File |
|---|---|---|---|
| `users` | An application user. | `email` (unique), `role`, `password_hash` (bcrypt), `permissions` (JSON), `tenant_id` (multi-tenancy seam). | [user.py](pharma_ci/app/models/user.py) |
| `watchlists` / `entity_follows` / `saved_searches` / `keywords` / `entity_aliases` | A user's interests, followed entities, saved queries; weighted keywords; and alias→canonical-name maps. | mostly `user_id`→`users` + the interest data. | [user.py](pharma_ci/app/models/user.py) |
| `user_indication_assignment` | Per-indication RBAC + recipient assignment (the scale-out replacement for `feed_recipients`). | `user_id`, `indication`, `role`, `channel` (to/bcc). | [user_indication_assignment.py](pharma_ci/app/models/user_indication_assignment.py) |
| `admin_audit_log` | Who changed what config, when. | `user_email`, `action`, `target`, `detail`. | [audit.py](pharma_ci/app/models/audit.py) |
| `article_comments` / `collections` / `collection_items` | Analyst notes on articles, and shareable "decks" of saved articles. | `article_id`, `assignee`; `share_token`. | [collab.py](pharma_ci/app/models/collab.py) |

### Workflows / Monitors / Scheduling

| Table | One-line purpose | Key columns & relationships | File |
|---|---|---|---|
| `workflows` / `workflow_runs` | A saved automation recipe (schedule + scope + action) and its run history. | `trigger_type`, `scope`/`delivery` (JSON), `frequency`, `hour` / `status`, `item_count`. | [workflow.py](pharma_ci/app/models/workflow.py) |
| `saved_screens` / `monitors` / `monitor_states` / `monitor_events` | A saved screen, a screen-on-a-cadence (monitor), its snapshots, and the classified deltas between runs. | `filter` (JSON); `cadence`; `result_hash` (no-change short-circuit); `kind` (added/removed/field_change). | [monitors.py](pharma_ci/app/models/monitors.py) |
| `scheduler_runs` | One row per dispatch tick — scheduling-throughput observability. | `channel`, `due`, `dispatched`, `tier_breakdown` (JSON). | [scheduler_run.py](pharma_ci/app/models/scheduler_run.py) |

> Note: the catalog above covers the ~50 most important tables. The
> [scripts/](pharma_ci/scripts/) directory contains another layer of operational tables
> (e.g. `feature_flags`, `backfill_runs`, `dr_drill_runs`, `pii_*`, `tenant_*`,
> `contract_probes`) created by `create_*` scripts rather than ORM models — these are
> infrastructure plumbing, not core domain data.

## Key concepts & terms

- **Table / row / column** — a table is a grid; a row is one record; a column is one field.
- **ORM (Object-Relational Mapping)** — a Python library (SQLAlchemy here) that lets us
  describe a table as a Python class; the class *is* the schema definition.
- **Primary key (PK)** — the unique ID of a row. Almost every table here uses a random
  `UUID` (a long unique string) so IDs never collide across machines.
- **Foreign key (FK)** — a column that stores another row's ID, wiring two tables together
  (e.g. `articles.source_id` points at `sources.id`).
- **Logical reference (FK-less link)** — a column that *means* "this is another row's ID"
  but the database does not enforce it. Used heavily for links into hypertables (which
  can't be FK targets) and for plane-isolation reasons. The trade-off: cleanup is the
  app's job, not the database's.
- **JSONB column** — a column holding a free-form JSON document. Used when the shape may
  evolve (e.g. `criteria`, `payload`, `scope`) so adding a field needs no migration.
- **TimescaleDB hypertable** — a Postgres table optimized for time-series data; it is
  automatically partitioned by a time column under the hood. Here: `articles`
  (`scraped_at`), `raw_documents` (`fetched_at`), `source_crawl_runs` (`started_at`).
- **pgvector / `Vector(1024)` / HNSW** — pgvector is a Postgres extension that stores
  numeric vectors (embeddings) and finds "nearest" ones; HNSW is the index that makes that
  search fast. Powers semantic search and semantic dedup.
- **`dedup_key`** — a stable identity string on intelligence tables (`catalysts`,
  `signals`, `curated_events`, `kg_edges`, `predictions`). Re-running a build **upserts**
  (insert-or-update) instead of creating duplicates.
- **Bi-temporal** — the knowledge-graph edges store *both* when a fact happened (`t_event`)
  and the interval it's believed true (`t_valid`/`t_invalid`), so superseded facts are
  invalidated, not deleted — enabling "as-of a past date" graph queries.
- **Migration / Alembic** — a versioned, ordered set of database change scripts. Alembic is
  the tool; the scripts live in [alembic/versions/](pharma_ci/alembic/versions/).
- **`feed_key`** — the short indication tag (`MASH`/`AUD`/`ALD`/…) used everywhere as the
  feed/indication scope. It equals `therapy_areas.key`.

## How it connects to the rest of the platform

- **Ingestion/scraping** (crawler + workers) writes `sources`, `source_crawl_runs`,
  `raw_documents`, then `articles`. See the Data Ingestion chapter.
- **The enrichment/filter pipeline** reads `articles`, writes `article_filter_log`,
  `article_ai_analysis`, `article_entities`, `article_embeddings`, and routes into
  `article_feeds`. See the AI Enrichment chapter.
- **The intelligence layer** reads articles + CT.gov and writes `landscape_trials`,
  `catalysts`, `signals`, `trial_changes`, `kg_*`, `predictions`, `curated_events`. See the
  Intelligence/Foresight chapters.
- **The Alerts/Delivery subsystem** reads enriched articles + `alert_rules` and writes
  `alerts`, `article_alert_outputs`, `email_logs`. See the Alerting chapter.
- **The API/feed layer** reads almost all of these to render the product; it owns the
  session lifecycle via `get_db()`.
- **Config/onboarding** reads/writes `therapy_areas`, `ontology_*`, `config_templates`,
  `feed_config_overrides`, `config_drafts` to add new indications without code changes.
- **Every AI call** across all of the above writes one `llm_usage` row for cost metering.

## Current state, gotchas & risks

- **The ORM is the source of truth — but not the whole truth.** Migration
  [0001_initial_schema.py](pharma_ci/alembic/versions/0001_initial_schema.py) builds the
  base schema from the models, but **many newer tables are owned by `create_*` scripts**,
  not by Alembic. There are only **two** real Alembic migrations
  ([0001](pharma_ci/alembic/versions/0001_initial_schema.py) and
  [0002](pharma_ci/alembic/versions/0002_add_matched_company.py)); everything after that is
  managed by the long [docker-compose.yml](pharma_ci/docker-compose.yml) init chain
  (`alembic upgrade head` → `reconcile_schema.py` → dozens of `create_*`/`add_*`/`seed_*`
  scripts). This is unusual and the team should know it: schema evolution is **scripts +
  idempotent DDL**, not classic numbered migrations.

- **The schema-reconcile self-heal ([reconcile_schema.py](pharma_ci/scripts/reconcile_schema.py)).**
  This is the most important "gotcha" to understand. The init chain runs scripts that load
  the *full* ORM model for a table, which assumes every column the model declares already
  exists. On a **fresh** database that's fine (`create_all` builds every column). But on a
  database that **predates a new feature**, the old table is missing the new column, so the
  first query crashes (e.g. `column users.tenant_id does not exist`) → init exits 1 → the
  API and workers never start → **production is down**. `reconcile_schema.py` runs right
  after `alembic upgrade head` and, for every existing table, does
  `ALTER TABLE … ADD COLUMN IF NOT EXISTS …` for any column the model declares but the DB
  lacks. It is deliberately conservative: **only adds nullable columns, never drops, alters,
  retypes, or touches data**, isolates per-column errors so one exotic type can't abort the
  run, and is a no-op once the schema is current. Missing whole *tables* are left to the
  dedicated `create_*` scripts (those carry FK/constraint shapes a blind `ADD COLUMN`
  couldn't reproduce). In plain terms: it's an automatic patch that keeps an upgrade from
  bricking the live database.

- **Hypertables can't be foreign-key targets.** Because `articles`, `raw_documents`, and
  `source_crawl_runs` are TimescaleDB hypertables, **you cannot point a real FK at them.**
  0001 explicitly drops the FKs into `articles` (see `_FKS_INTO_HYPERTABLES`) and rebuilds
  their primary keys as composite `(id, time_col)`. Consequence: dozens of tables
  (`catalysts`, `signals`, `trial_changes`, `collections`, `article_alert_outputs`,
  `entity_intel`, etc.) reference `article_id` as a **logical, unenforced** link. The
  database will **not** cascade-delete or block orphans for these — the application is
  responsible, and some links are explicitly allowed to "drift."

- **Two `feed_key` membership planes.** `article_feeds` is the authoritative
  article↔feed membership; `ArticleAIAnalysis.content_indications[]` is a derived cache.
  The `is_content` flag distinguishes "this feed is what the article is ABOUT" from
  "this article merely surfaced in this feed's crawl." Getting this wrong is how a T2D
  article wrongly counts as MASH — there are comments warning about exactly that.

- **Enums vs strings — a deliberate split.** Older core tables use real DB enums
  (`article_status_enum`, `priority_enum`, …) which require a migration to extend. Newer
  intelligence/config tables deliberately use **plain strings** for type/status columns so
  new kinds can be added without a migration. Both conventions are live; don't assume one.

- **`llm_usage` is hypertable-*ready* but not yet a hypertable.** It carries the composite
  `(id, created_at)` PK so a future step (`P4-F3`) can convert it with retention — but today
  it's a normal (growing) table. At high volume this is a watch-item.

- **One database, multi-tenancy is a seam, not yet enforced.** `users.tenant_id` and
  `llm_usage.tenant_id` exist as Phase-0 columns; today NULL means "platform-internal, sees
  everything." True tenant isolation is not yet wired through reads.

## What to know for the tech meeting

- **"It's one Postgres database, ~80 tables, defined as Python ORM classes in
  [app/models/](pharma_ci/app/models/) — that code is the source of truth."** Solid opener.
- **"The hottest path is `sources → raw_documents → articles → article_ai_analysis →
  alerts → email_logs`, plus the AI's read stored 1:1 per article."** Shows you understand
  data flow.
- **"Three tables are TimescaleDB hypertables (`articles`, `raw_documents`,
  `source_crawl_runs`) because they're time-series. The catch is hypertables can't be
  foreign-key targets, so anything linking to an article uses a logical, unenforced ID."**
  This is the single most likely deep question; have the answer ready.
- **"We have a self-healing schema step (`reconcile_schema.py`) that auto-adds missing
  columns on upgrade, so a feature's new column can't crash boot on an old prod database."**
  Engineers will respect that you know this exists and why.
- **"Schema evolution here is mostly idempotent `create_*`/`add_*` scripts run from
  docker-compose, with only two real Alembic migrations."** Be ready for the likely
  pushback: *"Why not standard migrations?"* — orient: it grew that way; reconcile_schema is
  the safety net; consolidating onto Alembic is a reasonable hardening project.
- **"The moat is the `curated_events` table — analyst-validated, deduped event history
  competitors can't scrape."** Business-relevant talking point.
- **Likely question — "How do you keep entity names consistent?"** → `entity_aliases` +
  the `canonical_entities`/`entity_symbology` resolution layer + the `ontology_*` vocabularies.
- **Likely question — "How do you control AI cost / prove it's flat as you scale?"** →
  every AI call writes an `llm_usage` row (tokens + dollar estimate), tagged by workload.
- **Likely question — "Can you delete a user / source cleanly?"** → real FKs cascade
  (e.g. `watchlists`, `source_crawl_runs`), but logical links into hypertables (`article_id`)
  do **not** — application-level cleanup applies, and some drift is tolerated by design.
- **Likely question — "How do you add a new indication without a deploy?"** → insert a
  `therapy_areas` row, point it at a `config_templates` class, layer
  `feed_config_overrides`; onboarding generators stage `config_drafts` for analyst approval.

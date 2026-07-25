# Current Architecture (as-built, July 2026)

## TL;DR

- The registry (`therapy_areas` + `pharma_ci/app/indications.py`) is real and live on the hot path — 4 rows today (BC_HRP, MASH, AUD, ALD), Redis-versioned TTL cache, ~24 call-sites across 18 modules — and the registry-driven fetch dispatcher (`use_feed_dispatchers`) is ON in prod. This part of the June design worked.
- But indication quality lives outside the registry. BC_HRP — the platform's only production-scale indication — has `config_template_key=NULL`, `ontology_term_id=NULL`, and gets its precision from a hand-written 267-line regex module (`pharma_ci/app/feed_scope.py`) plus a file side-channel (`pharma_ci/scripts/bc_config/`) that is COPY'd into Docker images and **absent from the init chain** — a fresh `docker compose up` reproduces MASH/AUD/ALD but not BC_HRP.
- Two membership planes coexist: the legacy scalar `articles.feed_key` and the authoritative N:M `article_feeds` plane (5,492 rows; `INGEST_NM_EXPAND=true`). `article_feeds` inverts a documented June "red herring" that called this plane dead.
- The pipeline is fetch → keyword gate → one fused LLM enrich+relevance call → registry-driven content tagging (`materiality.tag_indications`) → the one hard-coded per-indication precision gate (`feed_scope.py`, BC_HRP only) → `article_feeds` membership → skills/alerts. 12 Docker services today (June docs said 9): + ollama, live_worker_interim, live_worker_final.
- Since the June 18 Platform-Architecture snapshot (20 commits + a large uncommitted worktree), the platform both *activated* parts of the June design (dispatchers, `article_feeds`) and *bypassed* other parts for the one indication that actually scaled (BC_HRP skips MONDO binding, config templates, and the wizard entirely). See the [Drift](#drift-what-changed-since-the-june-docs) section.
- Sibling docs: [README.md](README.md) (study overview), [02-indication-coupling-audit.md](02-indication-coupling-audit.md), [03-scaling-bottlenecks.md](03-scaling-bottlenecks.md), [04-target-architecture.md](04-target-architecture.md), [05-indication-onboarding-playbook.md](05-indication-onboarding-playbook.md), [06-capacity-and-cost-plan.md](06-capacity-and-cost-plan.md), [07-migration-roadmap.md](07-migration-roadmap.md).

---

## System map

```mermaid
flowchart TB
    subgraph ingest["INGESTION"]
        FR["FreshRSS Greader pull\n472 feeds, global unread stream"]
        GN["Google News RSS\nper keyword_rule, BC_HRP=226"]
        SC["Scrapy listing fleet\n943 sources, 30-min tick"]
        API["API connectors\nCT.gov / PubMed / SEC / openFDA"]
    end

    subgraph gate["KEYWORD GATE"]
        KG["query_builder.match_entry_to_rules\nasset short-circuit / strict_topic_match"]
        FILT["app/filtering.py\nblocked/allowed publisher, include/exclude, staleness"]
    end

    subgraph enrich["ENRICH (workers/enrich_tasks.py)"]
        LQ["low-quality-title pre-gate"]
        TR["translate (non-EN -> EN)"]
        LLM["llm.enrich()\nONE call: relevance verdict + structured analysis"]
        TAG["materiality.tag_indications\nregistry keyword scan UNION ontology UNION keyword_rules"]
        SCOPE["app/feed_scope.py\napply_scope_gates — BC_HRP ONLY"]
        EMB["generate_embedding\nOllama bge-m3, local"]
    end

    subgraph route["FEED ROUTING"]
        MEM["app/membership.py\npromote_article_feeds -> article_feeds"]
        LEGACY["articles.feed_key\n(legacy scalar, still read by fallbacks)"]
    end

    subgraph alert["SKILLS / ALERTS"]
        SK["skills_runtime.route_skill\nscoped-wins per indication"]
        DOCX["branded .docx (skill engine)\ndocument profile = Opus"]
        REV["human review queue\nno auto-send"]
    end

    subgraph fe["FRONTEND (src/)"]
        FEED["FeedPage / ArticlePage"]
        INTEL["Intelligence workspace"]
        ADMIN["Admin: Indications / Skills / Sources"]
    end

    subgraph live["LIVE EVENTS (orthogonal vertical)"]
        CAP["capture (browser recorder)"]
        GEM["Gemini windowed transcription"]
        SHIP["ship -> native article + article_feeds"]
    end

    FR --> KG
    GN --> KG
    SC --> KG
    API --> KG
    KG --> FILT --> LQ --> TR --> LLM --> TAG --> SCOPE --> MEM
    LLM -.-> EMB
    MEM --> LEGACY
    MEM --> SK --> DOCX --> REV --> FEED
    MEM --> FEED --> INTEL
    ADMIN -.registry writes.-> TAG
    CAP --> GEM --> SHIP --> MEM
```

Registry reads (`therapy_areas` via `app/indications.py`) fan into the keyword gate (per-feed `keyword_rules`), the enrich prompt (`llm_vocab_block`), content tagging (`keyword_terms_for`), and skills routing (`skills_for`) — the one part of the system that is genuinely indication-count-agnostic. The one place indications are still **code, not data** is `app/feed_scope.py`, wired into three call sites (`materiality.content_indications`, `materiality.tag_indications`, `enrich_tasks.py` post-enrich) and mirrored by a hardcoded `if indication == "BC_HRP":` branch in `pharma_ci/app/catalyst_extract.py:214`.

---

## Subsystem: prior-art

**How it works.** The June 18 Platform-Architecture set (16 chapters) plus one July 13 chapter (`05-claude-subscription-backend.md`) and two scaling-plan operator guides (`ADD-AN-INDICATION.md`, `GO-LIVE-RUNBOOK.md`, June 15/16) already describe a complete multi-indication design: `therapy_areas` registry, MONDO ontology binding, a 4-step onboarding wizard (draft→approve gates), config-template inheritance, tier-based dispatchers behind ~12 feature flags, and dormant fail-closed tenancy. The claim was "indication #3,001 is a registry row, no code, no deploy." July reality both **activated** parts of that design (`use_feed_dispatchers=true` in the DB, `article_feeds` membership live) and **bypassed** other parts for BC_HRP — it is not MONDO-bound, uses no config template, and required a hand-built side-channel (`scripts/bc_config/` + `app/feed_scope.py` code + 7 client skill packs with two new forked engines).

**Key files.**

| Path | Role |
|---|---|
| `DOCS/Platform-Architecture/07-ontology-indications-and-onboarding.md` | June multi-indication blueprint (registry, MONDO, wizard, drafts, templates, bulk onboard) |
| `DOCS/Platform-Architecture/10-auth-tenancy-and-permissions.md` | Tenancy plan: dormant fail-closed `scope_gateway.py` |
| `DOCS/scaling-plan/ADD-AN-INDICATION.md` | Documented onboarding procedure, PBC worked example |
| `DOCS/scaling-plan/GO-LIVE-RUNBOOK.md` | Flag inventory + activation order (stale in places — see Drift) |
| `pharma_ci/app/indications.py` | Registry accessor, verified live |
| `pharma_ci/app/feature_flags.py` | DB-override flag layer; prod holds exactly one override |

**Live metrics.** 18 prior-art files / 4,035 lines read for this study. 20 commits on `pharma_ci/` since 2026-06-18, plus a large uncommitted worktree. Prod `therapy_areas`: 4 rows — MASH/AUD/ALD (`onboarding_status='active'`, legacy, config_template=`ci-default`, MONDO-bound) + BC_HRP (`onboarding_status='live'`, tier=`hot`, `config_template_key=NULL`, unbound). `article_feeds`: BC_HRP 3,530 / MASH 1,620 / AUD 201 / ALD 141. `config_templates`/`config_drafts`/`tenants` rows: 1/0/0. `ontology_terms`: 20 (seed only — full ~30k MONDO ingest never run).

---

## Subsystem: indication-registry

**How it works.** `pharma_ci/app/indications.py` is the single accessor: `get_enabled_keys`, `is_valid_feed`, `default_key`, `ctgov_query_for`, `keyword_terms_for`, `ctgov_queries`, `llm_vocab_block`, `get_tree`, `resolve_indication_key`, `all_areas`, each wrapped in a process-local dict cache keyed by a Redis `pharma:registry:version` int (verified read: `_cached()`, 30s TTL fail-open backstop, `bump_registry_version()` called on every mutation). `validate_key` enforces `^[A-Z][A-Z0-9_]{0,31}$` with `RESERVED_KEYS = {ALL, FAVORITES, NONE}` (verified). `FALLBACK_QUERIES`/`FALLBACK_TERMS` cover only MASH/AUD/ALD and are load-bearing today because those three rows have `keyword_terms=NULL` in prod — not a dormant fallback.

Write path: `pharma_ci/app/api/therapy_areas.py` (CRUD, rename/merge via `therapy_area_aliases`, purge) → `pharma_ci/app/onboarding.py` state machine (draft→activating→backfilling→live→paused/archived) → `pharma_ci/workers/onboarding_tasks.py` (one bounded `sync_indication` + trial backfill). Draft wizard: `pharma_ci/app/config_drafts.py` + `pharma_ci/app/onboarding_generate.py` (deterministic CT.gov query + one LLM call for synonyms/keyword_rules/competitors), never exercised in prod (`config_drafts=0` rows).

**Key files.**

| Path | Role |
|---|---|
| `pharma_ci/app/indications.py` | THE registry accessor + fallback literals |
| `pharma_ci/app/models/therapy_area.py` | Registry columns incl. `activity_tier`, `keyword_terms`, `config_template_key`, `ontology_term_id` |
| `pharma_ci/app/api/therapy_areas.py` | Registry CRUD + rename/merge/purge |
| `pharma_ci/app/onboarding.py` + `workers/onboarding_tasks.py` | Onboarding state machine + backfill, unused in prod |
| `pharma_ci/app/feed_scope.py` | Hardcoded BC_HRP sub-scope gate — biggest coupling point, NOT in the registry |
| `pharma_ci/app/materiality.py` | `tag_indications`/`is_subject` — the registry-driven decoupling pattern that works |

**Live metrics.**

| Metric | Value |
|---|---|
| `therapy_areas` rows (prod) | 4 |
| Live call-sites reading `app.indications` | ~24 across 18 modules |
| `use_feed_dispatchers` flag | ON (DB override) |
| `keyword_rules` per feed | BC_HRP 226, MASH 3, AUD 2, ALD 2 |
| `article_feeds` membership | BC_HRP 3,530 / MASH 1,620 / AUD 201 / ALD 141 |
| `config_drafts` / `therapy_area_aliases` rows | 0 / 0 |
| Tables keyed on `feed_key`/indication string, no FK | 38 |
| Hardcoded per-indication scope gates | 1 (`_SCOPE_GATES` has only `BC_HRP`) |

---

## Subsystem: sources-fetch

**How it works.** Three discovery engines. (1) Two per-indication "channel" fetchers — Google News RSS (one query per `keyword_rule`) and a FreshRSS Greader pull over a shared 472-feed **global** unread stream — both fanned out by a registry-driven tier-aware dispatcher. Verified in `pharma_ci/workers/celery_app.py`: `_periodic_feed_beats(use_dispatchers: bool)` at line 193 branches on `feature_flags.flag('use_feed_dispatchers')` (line 406) between two O(1) `dispatch_due_feeds` beats and, when the flag is off, six hardcoded lines starting at `"publisher-mash-every-20-min"` (line 212) — MASH/AUD/ALD only, no BC_HRP entry. (2) A per-source listing-crawl fleet of 943 `Source` rows, stealth-fetched every 30 min. (3) Weekly CTIS/ICTRP trial-registry adapters.

Source↔indication linking is the N:M `source_feeds` plane (681 links: BC_HRP 678, MASH/AUD/ALD 1 each) with a legacy `scrapegraph_config.feed_key`/`therapy_areas[]` mirror whose crawler fallback still hardcodes `KNOWN_FEEDS=("MASH","AUD","ALD")` in `pharma_ci/crawler/spiders/listing_spider.py` — any source for a new indication lacking a `source_feeds` row resolves `feed_key=None`.

**Key files.**

| Path | Role |
|---|---|
| `pharma_ci/workers/feed_dispatch_tasks.py` | Registry-driven tier-aware dispatcher (O(1) in indications) |
| `pharma_ci/app/scheduling.py` | Tier cadence tables, `select_due_indications` |
| `pharma_ci/workers/feed_fetch_tasks.py` | Google News channel + 12 req/60s pacing + circuit breaker |
| `pharma_ci/workers/freshrss_fetch_tasks.py` | Publisher channel (global unread stream + per-feed rule match) |
| `pharma_ci/crawler/spiders/listing_spider.py` | Listing extraction; `source_feeds`-first / `KNOWN_FEEDS`-fallback resolution |
| `pharma_ci/scripts/bc_config/README.md` | The worked per-indication source pack (673 sources + 451-feed OPML) |

**Live metrics.**

| Metric | Value |
|---|---|
| Sources total / active | 943 / 875 active, 36 failed, 25 degraded, 7 paused |
| `source_feeds` links | 681 (BC_HRP 678, MASH/AUD/ALD 1 each) |
| FreshRSS feeds | 472 (BC_HRP category 449) |
| Crawl volume 24h | 16,167 success / 894 distinct sources; 351,842 URLs found → 198 new (0.06% yield) |
| Productive sources 7d | 147 of 943 (15.6%) |
| Crawl cadence | 611 sources @30min, 305 force_browser |

---

## Subsystem: relevance-routing

**How it works.** Four stages: (1) a per-feed keyword gate at ingest (`query_builder.match_entry_to_rules`), (2) a fused LLM relevance+enrich call (`llm.enrich()`) whose `relevant` bool can drop the article — the standalone `llm.relevance_gate()` is dead in the runtime, (3) `materiality.tag_indications` (registry keyword scan UNION ontology UNION `keyword_rules.feeds_for_text`) with a subject-gate that drops incidental cross-tags (the MASH-nav-menu-leaks-into-BC fix), (4) `app/feed_scope.py::apply_scope_gates` as the last word. Verified: `_SCOPE_GATES = {"BC_HRP": bc_hrp_scope_verdict}` (`feed_scope.py:245-247`) and `catalyst_extract.py:214` (`if indication == "BC_HRP":`) are the only two hard code-coupling sites — read in full, `bc_hrp_scope_verdict` is a ~90-line cascade of hard-out/in-scope-rescue/soft-drop regex banks (37 tracked HR+/HER2- asset names, receptor-status phrases, wrong-subtype, non-therapeutic modality, bench-science, regulator boilerplate, other-cancer), calibrated against 718 live BC feed members (173 dropped, 0 false-drops on commercial-signal items, per its own docstring).

**Key files.**

| Path | Role |
|---|---|
| `pharma_ci/app/feed_scope.py` | THE hard coupling — BC-only sub-scope regex gate; `_SCOPE_GATES` registry |
| `pharma_ci/workers/enrich_tasks.py` | Routing orchestrator: fused enrich+relevance, tag_indications, membership write |
| `pharma_ci/app/materiality.py` | `content_indications`/`tag_indications` about-ness brain |
| `pharma_ci/app/llm.py` | `RELEVANCE_CRITERIA` prompt, registry-injected tracked areas |
| `pharma_ci/app/skill_routing.py` | Per-skill keyword/event_type `ROUTING` table — hardcoded BC_HRP + MASH lanes |

**Live metrics.**

| Metric | Value |
|---|---|
| Hardcoded HR+/HER2- asset regexes | 37 |
| `feed_scope.py` size / BC share | 267 lines (verified), ~100% BC-specific |
| Wired scope gates | 1 of N feeds |
| Linter indication coverage | 3 keys (MASH/AUD/ALD); BC_HRP uncovered |
| Standalone `relevance_gate()` runtime callers | 0 (dead) |

---

## Subsystem: config-vocab

**How it works.** Two parallel worlds. MASH/AUD/ALD are configured by **hardcoded Python literals** inside `seed_*.py` scripts that run in the docker-compose init chain. BC_HRP was re-architected onto **data files** (`pharma_ci/scripts/bc_config/` + `config/*.opml`) applied by generic, indication-agnostic loaders (`load_keyword_rules_from_assets.py`, `load_query_sources_from_assets.py`, `load_competition_groups_from_assets.py`, `load_entity_aliases_from_assets.py`, `set_feed_keyword_terms.py`, `set_trial_acronyms.py`, `import_sources_csv.py`) — but those loaders and BC's registry row are **not in the init chain**. `Dockerfile`'s `COPY . .` bakes `scripts/bc_config/` and `config/*.opml` into every image; compose volumes mount `../TEMPLATES`, `../skills`, `../DOCS/files`, `../dist`, `live_media` — not `scripts/` or `config/`. So editing the files on the host has zero effect until a rebuild, and a fresh DB never gets BC_HRP's config at all.

**Key files.**

| Path | Role |
|---|---|
| `pharma_ci/scripts/bc_config/assets.json` | 333 assets × 19 fields, hand-extracted from the analyst's Excel |
| `pharma_ci/scripts/bc_config/bc_keyword_terms.txt` | 169 content-classification terms |
| `pharma_ci/scripts/bc_config/bc_trial_acronyms.csv` | 74 trial acronyms |
| `pharma_ci/config/breast_cancer_feeds.opml` | 451 FreshRSS feeds, manual import |
| `pharma_ci/scripts/seed_listing_sources.py` etc. (7 scripts) | MASH side of the fork — hardcoded Python literals |
| `pharma_ci/scripts/bind_indications_to_mondo.py` | `_INDICATION_MONDO` hardcoded MONDO pins |

**Live metrics.**

| Metric | Value |
|---|---|
| `bc_config/` files | 6 |
| Generic indication-agnostic loaders | 7 |
| MASH-hardcoded seed scripts | ~7 |
| `bc_config` loaders in the init chain | 0 |
| `mash_config/` directory | 0 (does not exist — `bc_config` is a BC-only fork) |
| Config-as-template resolver | OFF (`config_template_enabled=False`) |

---

## Subsystem: data-model

**How it works.** Single Postgres 16 + TimescaleDB + pgvector database (`pharma_ci`, 428 MB, 122 tables, 379 indexes, 83 FKs — only 11 tables FK `therapy_areas.key`), MinIO for `.docx` artifacts. Spine: `sources` → `raw_documents` → `articles` (hypertable, composite PK `(id, scraped_at)`, 83% `filtered_out`) → `article_ai_analysis`/`article_entities`/`article_embeddings`. Two membership planes: the legacy scalar `articles.feed_key` and the authoritative N:M `article_feeds` (`UNIQUE(article_id, feed_key)`, `is_content` discriminator) — both live, with `INGEST_NM_EXPAND=true`. Migrations run via ~90 idempotent DDL scripts in `pharma_ci/scripts/`, not alembic (frozen at revision `0003_source_repair`).

**Key files.**

| Path | Role |
|---|---|
| `pharma_ci/app/models/article.py` | Article hypertable model; no DB FKs can target it |
| `pharma_ci/app/models/article_feed.py` | Authoritative N:M membership plane |
| `pharma_ci/app/membership.py` | `promote_article_feeds`, `feed_membership_clause` (the flag-switch) |
| `pharma_ci/app/scope_gateway.py` | Fail-closed tenant-scope registry — no-op today (`tenants=0`) |
| `pharma_ci/scripts/` (~90 scripts) + `pharma_ci/alembic/versions/` (3 revisions) | Real schema-evolution mechanism |

**Live metrics.**

| Metric | Value |
|---|---|
| DB total size | 428 MB |
| `articles` | 17,462 (94 MB): filtered_out 14,535 (83%) / processed 2,235 |
| `source_crawl_runs` | 515,847 rows / 140 MB in 27 days, **no retention policy** |
| `article_embeddings` | 3,381 rows × Vector(1024) = 46 MB (largest single object) |
| `llm_usage` ledger rows | 0 (365d retention attached, wired only from live transcription) |
| Governance tables (tenants, tenant_indication_grant, etc.) | 0 rows each |
| Duplicate indexes | `article_feeds` has 8 incl. exact dupes |

---

## Subsystem: enrichment

**How it works.** Per-article: `enrich_article` (`pharma_ci/workers/enrich_tasks.py`, queue `enrich`, concurrency 4, soft/hard limit 120/150s) → low-quality-title pre-gate → `translation.ensure_english` → `llm.enrich()` (ONE JSON call, relevance verdict is a field of it, `tracked_areas` injected via `indications.llm_vocab_block(db)`) → relevance drop (honoring trusted-KOL/regulator carve-outs) → `materiality.tag_indications` → `feed_scope.apply_scope_gates` → `priority.score_article`/`materiality.score` (pure rule sums, no LLM) → `membership.promote_article_feeds` → `persist_article_entities` → `_maybe_create_realtime_alert` (auto-alert, +1 LLM call for the `.docx`) → `generate_embedding` (local Ollama bge-m3) + L3 semantic dedup.

**Key files.**

| Path | Role |
|---|---|
| `pharma_ci/workers/enrich_tasks.py` | The enrichment orchestrator |
| `pharma_ci/app/llm.py` | `enrich()` = the single per-article relevance+structure call |
| `pharma_ci/app/catalyst_extract.py` | Catalyst mining; hardcoded `indication == 'BC_HRP'` branch at line 214 (verified) |
| `pharma_ci/app/embeddings.py` + `app/dedup.py` | Ollama bge-m3 local embeddings + cosine≥0.88 dedup |

**Live metrics.**

| Metric | Value |
|---|---|
| Per-article LLM cost (typical EN article) | 1 enrich call + 1 local embed |
| `enrich` queue concurrency | 4 (quota-bound) |
| Collation profile (config default) | ollama gemma3:4b — prod likely overridden to DeepSeek (unverified without DB) |
| Corpus catalyst cap | ≤120 high/medium articles/day, GLOBAL |
| Registry cache | 30s TTL + Redis version invalidation |

---

## Subsystem: skills-engine

**How it works.** A "skill" is a filesystem pack under `skills/<slug>/` whose `SKILL.md` frontmatter declares its LLM instructions, indications served, and render engine (`sections`/`blocks`/`blocks_framed`/`boxed`). `skills_runtime.py` loads them, matches a company from the pack's closed corpus, calls the document LLM profile for a JSON spec, and shells out to the pack's own `build_*.py`. Routing is indication-scoped ("scoped-wins"): BC_HRP → the 7 `stemline-*` packs only; everything else falls to the 6 `mash-*` packs, which declare `indications:["*"]` — the generic catch-all. There is no client/tenant concept in the skills layer; a skill binds to an indication key, and client identity is a slug-naming convention plus hardcoded branding in the builder/template/corpus.

**Key files.**

| Path | Role |
|---|---|
| `pharma_ci/app/skills_runtime.py` | Core engine: `skills_for`/`serves`/`route_skill`, `_ENGINES` registry |
| `pharma_ci/app/skill_routing.py` | `ROUTING` table (9/13 skills covered) |
| `skills/<slug>/SKILL.md` | Per-pack contract: frontmatter + LLM system prompt |
| `pharma_ci/scripts/create_tenant_tables.py` + `app/entitlements.py` | The only "client" concept: `tenants` + `tenant_indication_grant` |

**Live metrics.**

| Metric | Value |
|---|---|
| Skill packs total | 13 (6 mash-*, 7 stemline-*) |
| Render engines | 4 |
| Broken packs | 1 (`stemline-clinical-data-readouts`: `spec_format: boxed_readout` is not an `_ENGINES` key — every run 502s, still offered live) |
| Client/tenant → skill links in the data model | 0 |
| `auto_skill_alerts` gate | absent from `config.py`/`FLAG_REGISTRY` (a test for it exists, untracked) |

---

## Subsystem: llm-inventory

**How it works.** Every LLM call funnels through `app/llm.py::_chat`, resolving a named PROFILE (collation/alert/document/scrape/embeddings/event_structuring/event_exec_summary) to `{provider, model, api_key}` via `resolve_profile()` — a per-call `ai_model_configs` SELECT, env-default fallback. Prod rows (queried live): `alert`=deepseek/deepseek-chat, `collation`=deepseek/deepseek-chat, `scrape`=deepseek/deepseek-chat, `document`=anthropic/claude-opus-4-8 (contradicting both the code docstring, which claims collation runs free on local Ollama, and the operator's own memory note that the client `.docx` runs on DeepSeek — it runs on Opus via the API, and the Claude-subscription toggle is dormant in prod). Keys are Fernet-encrypted (`app/crypto.py`), decrypted once at `resolve_profile`.

**Key files.**

| Path | Role |
|---|---|
| `pharma_ci/app/llm.py` | Central dispatcher, 5 backends, single Fernet-decrypt choke point |
| `pharma_ci/app/claude_subscription.py` | Subscription backend; the ANTHROPIC_API_KEY-silently-wins trap fix — dormant in prod |
| `pharma_ci/app/llm_metering.py` | `record_llm_usage` → `llm_usage` ledger — wired only at `live_tasks.py:829-832` |
| `pharma_ci/app/api/analytics.py` | Admin LLM-cost view — sums only 2 of ~7 LLM lanes |

**Live metrics.**

| Metric | Value |
|---|---|
| Articles created / 24h | 261 |
| Enrich calls/day (dominant recurring spend) | ~200-260 |
| Branded `.docx` (document=anthropic/claude-opus-4-8) / week | 68 (~10/day) — costliest lane |
| `llm_usage` ledger rows / 30d | 0 |
| Embeddings | ollama/bge-m3 local, $0 |

---

## Subsystem: frontend

**How it works.** React/Vite SPA (`src/`, 130 TS/TSX files), no URL router — all navigation is React state. News is a Home card grid (`GET /feed/home`) → `FeedPage`/`ArticlePage` and 9 per-feed config screens, all keyed by an opaque `indication` string used as `feed_key`. Source Manager, Live Events, and Intelligence all consume the `/therapy-areas` registry live. Coupling survives in one hard functional block (`WorkflowsApp.tsx:14`, `INDICATIONS = ['MASH','AUD','ALD']` renders the workflow-scope checkboxes) and one hard deliverable defect (`src/services/docxExport.ts:24`, `ALERT_BRAND='MASH CI Alert'` for every indication's client-side export). Auth is flat RBAC (`permissions[]` + `view.*` section visibility); the backend's dormant tenant-entitlement layer (`tenant_id` + `tenant_indication_grant` + `scope_gateway.py`) has no admin screen.

**Key files.**

| Path | Role |
|---|---|
| `src/news/api.ts` | Typed feed/config API client, incl. `TherapyAreaLite` |
| `src/workflows/WorkflowsApp.tsx` | Hardcoded `INDICATIONS` scope checkboxes |
| `src/services/docxExport.ts` | Client-side `'MASH CI Alert'`-branded export |
| `src/intelligence/IntelligenceApp.tsx` | Indication segmented control, defaults to `'MASH'` |
| `tests/_auto/skill-dropdown-bc-test.mjs` | E2E proof the article skill dropdown is indication-scoped |

**Live metrics.**

| Metric | Value |
|---|---|
| `indication` references in `src/` | 543 across 57 files |
| Hardcoded MASH/AUD/ALD lists in `src/` | 4 + 1 brand string + 1 acronym set |
| URL routing | 0 |
| Per-indication access control in the UI | none |

---

## Subsystem: infra-deploy

**How it works.** Single Windows PC (16GB RAM), Docker Desktop/WSL2, no cloud infra, no git remote. Three worktrees: prod (`main`, `pharma_ci`), staging (`staging`, `pharmaci_staging`), and an undocumented third (`pharmaci_live`). `docker-compose.yml` defines 12 services; 11 run persistently. Verified: `_periodic_feed_beats` in `pharma_ci/workers/celery_app.py` (line 193) and `feature_flags.flag('use_feed_dispatchers')` gate at line 406. The `init` container is a single chain of 112 `python scripts/*.py` invocations, gated `depends_on: postgres: condition: service_healthy`, with every app-tier service gated on `init: condition: service_completed_successfully` — the documented ~10-min "compose-up init-hang" trap.

**Key files.**

| Path | Role |
|---|---|
| `pharma_ci/docker-compose.yml` | Full topology: 11 services + init/ollama-pull one-shots |
| `pharma_ci/workers/celery_app.py` | Queue topology, routing, Beat schedule (28 active entries) |
| `Start-Public-Server.ps1` / `Promote-StagingToProduction.ps1` | Deploy + promote |

**Live metrics.**

| Metric | Value |
|---|---|
| Persistent Docker services | 11 (verified via `docker ps`) |
| Init-chain script count | 112 + 1 alembic |
| Active Beat schedule entries | 28 |
| celery_worker queues sharing one 4-slot pool | 6 (crawl, crawl_low, filter, enrich, dispatch, ctgov) |
| mem_limit-capped services | 2 of 11 (only the two live workers) |

---

## Subsystem: live-events

**How it works.** CI Scientists Live (`workers/live_tasks.py`, `app/live/*`) is a mostly indication-agnostic capture→transcribe→structure→ship pipeline on its own two Celery queues (`live_interim`, `live_final`) and its own MinIO bucket. Every `live_events` row carries a `feed_keys` ARRAY(Text) validated against `therapy_areas.key` (`app.entitlements.get_visible_indications`) and used at ship time as the literal `feed_key(s)` the resulting article is attached to. Per-event vocabulary and highlight screening are free-text typed per event and passed straight through — NOT drawn from the registry or `bc_config`'s curated asset lists.

**Key files.**

| Path | Role |
|---|---|
| `pharma_ci/workers/live_tasks.py` | Main live Celery task module (1,305 lines) |
| `pharma_ci/app/live/structuring.py` | Post-call stages S1-S9; `s6_highlights` is per-`feed_key`, not registry-enriched |
| `pharma_ci/app/live/ship.py` | Publishes into the production feed as a native `articles` row |

**Live metrics.**

| Metric | Value |
|---|---|
| `live_worker_interim` mem_limit | 2g, concurrency=12 threads |
| `live_worker_final` mem_limit | 2500m, concurrency=1 prefork |
| `celery_worker` mem_limit | none (observed peak 2,964MB) |

---

## Drift: what changed since the June docs

The June 18 Platform-Architecture set (16 chapters, predating 20 subsequent commits + an uncommitted worktree) got some things right and missed a growing layer of post-doc machinery.

**Activated as planned:**
- `feature_flags` DB table now has `use_feed_dispatchers=t` and `pharma_ci/workers/celery_app.py:406` builds the beat layout from it (verified) — a post-doc DB-override layer (`app/feature_flags.py`) supersedes the runbook's ".env, restart-required" mechanism for most flags.
- All 4 registry rows are `tier=hot` per the runbook's step-4 recipe.

**Inverted:**
- Doc 03's "RED HERRING — `article_feeds`/`feature_flags` empty is expected, scalar `feed_key` is live" is now false. `.env INGEST_NM_EXPAND=true` and `article_feeds` is the authoritative populated plane (5,492 rows; `membership.py` upserts `ON CONFLICT (article_id,feed_key)` — the constraint whose absence once silently broke feeds).

**Bypassed:**
- BC_HRP has `ontology_term_id=NULL` and `config_template_key=NULL`; prod `ontology_terms=20` (seed only), `config_templates=1` row, `config_drafts=0`, `tenants=0`; `CONFIG_TEMPLATE_ENABLED` is absent from prod `.env` and has no DB override — the resolver path is OFF in prod despite the runbook's "ALREADY LIVE" claim.
- PBC (the runbook's worked example) is absent from the prod registry.

**Post-doc machinery the June set doesn't know about:**
- `app/feed_scope.py` content-scope gate with hardcoded HR+/HER2- regexes, wired into enrich (`enrich_tasks.py` post-enrich call).
- Subject-gate + cross-tag domination in `materiality.py` (the nav-boilerplate MASH-in-BC fix).
- Multi-provider embeddings (`embeddings.py`: ollama bge-m3 default) — doc 04's "OpenAI-only, voyage unused" is dead.
- 6 LLM profiles + `claude_subscription` provider with lane-split routing (documented correctly only in the July 13 doc).
- The skills engine grew an `_ENGINES` registry (`sections`/`blocks`/`boxed`) + scoped-wins `skills_for` so 7 Stemline BC packs own the BC lane.
- The live vertical added 3 compose services (`ollama`, `live_worker_interim`, `live_worker_final`) → 12 services vs. the documented 9; `celery_worker` concurrency default is 4 vs. the documented 8.

**Still true as documented:** the registry API (`validate_key`, `RESERVED_KEYS`, `get_enabled_keys`, `llm_vocab_block`), the init-chain pattern, the no-auto-send review queue, the prod=main-worktree promote flow, and `tag_indications` as the single tagging brain (now reading registry `keyword_terms` — BC_HRP carries its 169 `bc_config` vocab terms there; MASH/AUD/ALD rows have NULL vocab).

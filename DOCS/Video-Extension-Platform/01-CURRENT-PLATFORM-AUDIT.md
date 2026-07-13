# 01 — Current Platform Audit (ground truth for this extension)

Verified 2026-07-06 on branch `feat/onclive-kol-capture`. Every claim below carries a file:line
reference. If implementation ever contradicts this doc, re-verify against the repo — the repo wins.

---

## 1. Runtime topology

Windows 11 host → PowerShell orchestration → **Docker Compose** stack (`pharma_ci/docker-compose.yml`)
→ Cloudflare tunnel exposes port 8000 publicly.

| Service | Image / build | Port (host) | Role |
|---|---|---|---|
| `postgres` | `timescale/timescaledb-ha:pg16` | none (internal only) | TimescaleDB + pgvector; `articles` is a hypertable |
| `redis` | `redis:7-alpine` | 127.0.0.1:6379 | Celery broker (db 1) + result backend (db 2) |
| `minio` | `minio/minio:latest` | 127.0.0.1:9000/9001 | S3 buckets: `pharma-ci-raw`, `-pdfs`, `-screenshots`, `-alerts` (`app/config.py:34-42`) |
| `api` | Dockerfile (python:3.11-slim) | 127.0.0.1:8000 | FastAPI/uvicorn 2 workers; serves the built SPA from `STATIC_DIR` (`app/main.py:173-193`) |
| `celery_worker` | same image | — | Queues `crawl(16) crawl_low(2) filter(32) enrich(4) dispatch(2) ctgov(8)` (`workers/celery_app.py:132-150`) |
| `celery_beat` | same image | — | Periodic dispatch (`workers/celery_app.py:78+`) |
| `flower` | same image | 127.0.0.1:5555 | Celery monitoring UI |
| `freshrss` | freshrss | 127.0.0.1:8081 | Publisher-feed aggregator |
| `ollama` (+`ollama-pull`) | ollama/ollama | internal | Local LLM/embeddings: `gemma3:4b`, `bge-m3` (1024-dim) |
| `init` | same image | one-shot | `alembic upgrade head` + ~150 idempotent `scripts/create_*/seed_*/add_*` scripts (`docker-compose.yml:54-120+`) |

Scripts: `Start-Public-Server.ps1` (first run: .env, npm build, compose up, tunnel),
`Start-Production.ps1` (idempotent daily start; never rebuilds dist if present, never restarts a
running tunnel), `Start-Staging.ps1` (port 8001), watchdog in `DOCS/Monitoring details/`.
Prod = `main` worktree; staging = sibling worktree; promote = merge staging→main + rebuild
(see memory/staging-to-production-promote).

**Consequences for Live:** new backend code = new module + router in the same api image; heavy ASR
work = a new compose service on the same image (or a dedicated one) consuming a new Celery queue;
media = a new MinIO bucket + a shared volume; schema = a new `scripts/create_live_event_tables.py`
appended to the init chain (repo convention).

## 2. The four indications / feeds

- Registry table: `therapy_areas` — `key` (String 32, unique), label, enabled, tier, onboarding
  lifecycle (`pharma_ci/app/models/therapy_area.py:21-69`).
- Cached accessor with Redis version-stamping: `pharma_ci/app/indications.py:35-99`
  (MASH / AUD / ALD hardcoded fallbacks at :37-53; BC_HRP onboarded via registry).
- Config guardrail list for oncology KOL routing: `oncology_feed_keys: ["BC_HRP"]`
  (`app/config.py:168`).

**Live events must reference `therapy_areas.key` values** (the membership insert joins
`therapy_areas` to stay FK-safe — `app/membership.py:73,143`).

## 3. Articles & the feed read path

### `articles` (TimescaleDB hypertable, partitioned on `scraped_at`; composite PK `id, scraped_at`)
`pharma_ci/app/models/article.py:64-142`. Columns that matter to SHIP:

| Column | Notes |
|---|---|
| `url` / `canonical_url` | String(2048); URL-hash is dedup L1 → shipped articles need a **unique stable URL** |
| `title`, `cleaned_text`, `word_count`, `language` | `cleaned_text` is what the article page renders (plain `whitespace-pre-wrap`) and what enrichment/templates consume |
| `published_at` | tz-aware; ranking fallback |
| `event_date` | tz-aware, indexed — **true development date**; feed sorts/filters on `coalesce(event_date, published_at)` (`app/api/feed.py:40`) |
| `status` | Enum `new→processing→processed` / `duplicate` / `filtered_out` / `failed` — only `processed` non-duplicate shows in feeds |
| `feed_key` | legacy scalar surfacing feed (still the read path while `ingest_nm_expand` is OFF — `app/membership.py:95-113`) |
| `content_type` | today: `news`/`trial_update`/`filing`/`conference` — we add `event_capture` |
| `source_tier` | 1=primary, 2=trade, 3=aggregator — shipped items are tier 1 |
| `content_hash` | SHA-256 of first 2000 chars (dedup L2) |
| `publisher`, `source_id`, `scraped_at` | `scraped_at` must be set on insert (partition column) |

**Important:** the hypertable **cannot be an FK target** — sibling tables link by plain
`article_id` UUID columns without constraints (comment at `app/models/trial_change.py:78-80`).
All `live_*` tables must do the same.

### `article_ai_analysis` (`app/models/enrichment.py:90-166`)
headline, summary, key_facts JSONB, `event_type` (String 100), companies JSONB, products[],
indications[] + provenance (`indication_source` = content|feed_prior|**manual**), priority (+score,
reasoning), **materiality int 0-100**, `subject_match` bool, `competitive_implications` ("so-what"),
affected_assets[], model/prompt versions, tokens_used.

### `article_feeds` membership plane (`app/models/article_feed.py:25-48`)
`article_id`, `feed_key` (FK→therapy_areas.key), `matched_by`, `routing_basis`
(keyword_rule | source_crawl | content_scan | **manual**), `is_content` bool,
UNIQUE(article_id, feed_key) enforced by ON CONFLICT targets (`app/membership.py:74,144`).
Write helpers: `promote_article_feeds()` (:42, content plane upsert) and
`attach_article_to_feeds()` (:116, INSERT-only, takes routing_basis — ideal for `manual` ship
attaches; currently dormant/unit-proven).

### `article_embeddings` (`app/models/enrichment.py:169-191`)
Vector(1024). Written by `generate_embedding` task (`workers/enrich_tasks.py:493-559`); provider
resolved per call (`app/embeddings.py:46+`, default Ollama bge-m3). Semantic dedup: same-feed,
14-day window, cosine ≥ 0.88 → `mark_duplicate()` unions memberships onto the primary
(`app/dedup.py:36-120`). **Ship must compute an embedding** so later external coverage of the same
call dedups INTO our first-party item.

### Feed API
- `GET /feed/home` (`app/api/feed.py:355`), `GET /feed/{indication}` (:394) with
  `search, priority, event_type, date_from, date_to, view, limit≤200, offset`.
- Row assembly `_feed_rows` (:266-352); page-level sidecar attach
  `_trial_change_sidecars_for_page` (:243-263) — **the pattern we clone** for the
  `event_capture` sidecar (one query per page, keyed by article).
- Response schemas: `FeedNewsItem` incl. `trial_change: TrialChangeSidecar | None`
  (`app/schemas/feed.py:24-116`).

## 4. Ingestion write path (what SHIP reuses)

`enrich_article(article_id)` (`workers/enrich_tasks.py:181-451`), on queue `enrich` (concurrency 4,
120s soft limit):
1. `llm_enrich(title, cleaned_text, feed_topic, tracked_areas)` → 22-field JSON (`app/llm.py:426-465`; body capped at `_MAX_BODY_CHARS = 8000`, `llm.py:41`).
2. **Relevance gate** (:204-229): if feed's `ai_relevance_enabled` AND LLM says not relevant AND
   publisher is not a trusted KOL publisher → `status=filtered_out`. The
   `is_trusted_kol_publisher` carve-out (:215-221) is the **precedent for a manual-ship bypass**.
3. Indication assignment `tag_indications()` (content wins; feed_key weak prior) (:231-268).
4. `materiality.score(event_type, priority, source_tier, subject_match)` → 0-100
   (`app/materiality.py:270-291`; `EVENT_WEIGHT` dict at :18-53 — needs `earnings_call` etc. added).
5. Membership PROMOTE (`membership.promote_article_feeds`, :366-409) + cache derive.
6. Entities persist; `status=processed`; optional auto-alert `_maybe_create_realtime_alert`
   (pending_review only, never auto-sent); embedding enqueued; CT.gov change detect if
   `content_type=="trial_update"` (:412-441).

## 5. LLM layer & client-ready output

- **Profiles** resolved *per call* from `ai_model_configs` table (AI Settings UI) with env
  fallbacks (`app/config.py:68-81`): `collation` (default `ollama:gemma3:4b`), `alert` (default
  `openai:gpt-4o-mini`), `embeddings` (default `ollama:bge-m3`), `scrape`. Providers: OpenAI,
  DeepSeek (OpenAI SDK + base_url `https://api.deepseek.com`), Anthropic (`anthropic>=0.39`),
  Gemini, Ollama. Global `_LLM_TIMEOUT_S = 60` (`app/llm.py:49`).
- **Client-ready output** = alert generation: event_type → category template
  (`app/alert_templates.py:47-57` — note **`TEMPLATES/earnings-call.md` and
  `TEMPLATES/conference-news.md` exist but are NOT yet in that map**) → `run_template(system,
  article_body[:16000], background_intel)` (`llm.py:517`, cap `_MAX_TEMPLATE_BODY_CHARS = 16000`)
  → prose alert → optional humanization template → skills runtime renders **branded .docx** into
  MinIO `pharma-ci-alerts`.
- **Frontend trigger:** "Run CI Skill" on the article page →
  `POST /articles/{id}/alert/skill`, download via `GET /articles/{id}/alert/docx`
  (`src/news/ArticlePage.tsx:578-808`, `src/news/api.ts:567-579`).
- Export engine for XLSX/PPTX exists under `app/export/` (openpyxl + python-pptx in
  `pharma_ci/requirements.txt:57-58`) — future option: auto-deck from captured slides.

## 6. Frontend (React SPA + Electron shell)

- Vite 6 / React 19 / Tailwind 4 / lucide-react / motion; **no react-router** — `App.tsx` holds
  `appMode` state (`src/App.tsx:37`) and renders per mode (~:438-450). Electron 42 wrapper exists
  for desktop; the SPA is also served by the API (`STATIC_DIR`).
- Top navigation `src/components/TopNav.tsx` — zones Read | Work | Operate with
  `canViewSection(key)` RBAC gating; **insertion point for the Live Events tab: after Workflow,
  before the Console divider (`TopNav.tsx:91`)**.
- News subsystem `src/news/`: `NewsApp.tsx` (internal router), `FeedPage.tsx` (filters incl. the
  From/To date-range UI), `ArticlePage.tsx` (renders `cleaned_text` as `whitespace-pre-wrap`
  :502; **no image rendering today**; no markdown in news despite react-markdown being installed).
- Rich-inline precedent: `src/news/TrialChangeDiff.tsx` (field rows + provenance + materiality
  bands) used at `ArticlePage.tsx:406-427` and on feed cards — the visual template for the
  event-capture panel.
- API client `src/news/api.ts` — typed fetch wrappers; `FeedNewsItem` at :90-118.
- Conventions: useState-only state, inline notice banners (no toast lib), dark mode via
  `html.dark`, compact density via `html.compact` (`src/theme.ts`), inner-scrolling containers
  (see `src/news/ScrollToTop.tsx`).

## 7. Auth & RBAC

JWT HS256 Bearer on every endpoint except `/auth/login`, `/health`, `/unsubscribe`, static
(`app/main.py:76-80`, `app/api/auth.py`). Users: role admin/member + JSONB permission keys +
section visibility keys consumed by `canViewSection()` — a new **`liveevents`** section key gates
the tab, and `live.*` permission keys can gate ship/delete. Multi-tenancy fields exist but dormant.

## 8. Async & scheduling

Celery 5.4 + Redis; per-task time-limit overrides are established practice
(`workers/celery_app.py:112-127`; app ceiling 3300s/3600s — a long-running live loop task must
override its own limits). Beat schedules hardcoded or registry-driven (flag `use_feed_dispatchers`,
`app/config.py:206`). **No WebSocket/SSE anywhere in the backend today**; the frontend polls.
Windows/celery caveat: fresh DB pool per worker child (`celery_app.py:57-72`).

## 9. Adjacent plans to stay consistent with

- **Congress-Coverage-Plan** (DOCS/Congress-Coverage-Plan/06-authoritative-corrected-spec-v6.md):
  inline-attach-by-identifier over separate feeds; centralized embargo gate (`embargo_at` +
  fail-closed read gate); dedup collapses multi-source coverage. Live congress-session capture is
  the "during" phase that plan defers — our artifacts should carry `embargo_at` (nullable) so the
  congress gate can apply if a session is embargoed.
- **Catalyst layer** (DOCS/Platform-Architecture/05): `catalysts` table already models
  earnings/conference dates with `.ics` calendar export — Live events sync *into* it (see
  11-scheduling §4) rather than duplicating a calendar system.
- **Redesign prompt**: keep the new tab inside the existing Read|Work|Operate shell; data-as-hero
  styling for the studio and sidecar cards.

## 10. Constraints & lessons this design must respect

1. **Relevance-gate re-judging kills curated content** (OncLive incident, memory
   `onclive-kol-capture-gap`) → ship path bypasses the gate explicitly (09-ship §4).
2. **Keyless-local beats metered-cloud for always-on load** (OpenAI 429 embeddings outage → Ollama
   bge-m3, `app/config.py:56-66`) → ASR defaults to local faster-whisper, cloud optional.
3. **Disk can fill catastrophically** (81 GB WSL incident, memory `docker-wsl-seqrite-block`) →
   hard media budget + janitor task + full-video capture OFF by default (12-deployment §5).
4. **`article_feeds` writes must target the UNIQUE(article_id, feed_key) constraint** (memory
   `feed-not-visible-article-feeds-constraint`) — use the existing helpers, never hand-rolled SQL.
5. **Docker Desktop can be blocked by Seqrite EDR on this box** (WSL 0xd0000022) — deployment doc
   carries the symptom + workaround pointer.
6. **The live-mounted `dist/` gotcha** (memory `sources-multi-indication-and-deploy`): rebuilding
   the SPA changes prod immediately; ship UI changes deliberately.
7. Feeds are tenant/RBAC-scoped via `get_visible_indications` — event→indication pickers must use
   the same helper, not a raw registry read.

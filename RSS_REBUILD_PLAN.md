# CI Scientists — RSS Extraction Rebuild Plan

> **Hand-off document.** A fresh session should read this top-to-bottom, then
> execute the TODO in section 6. Everything needed is here.

---

## 1. Context — where the project is today

CI Scientists is a pharma competitive-intelligence news app.

- **Backend** `C:\Dikshant\Pharmapulse Ci\pharmapulse-ci v5\pharma_ci` — FastAPI +
  Celery + Postgres + Redis + MinIO, all in Docker (`docker compose`).
- **Frontend** `C:\Dikshant\Pharmapulse Ci\pharmapulse-ci v5\src` — React + Vite,
  the `src/news/` module is the live product (`npm run dev`, port 3000).
- Backend API on port 8000.

**Current pipeline (to be replaced):**
```
FreshRSS (separate PHP app, 315 feeds) → crawler → full-text fetch
  → Stage A keyword → Stage B NER → Stage C LLM relevance   (the "funnel")
  → AI enrichment → Postgres → News UI
```
The funnel filters relevance *after* fetching everything. The **Manage Keywords /
Alert Criteria / Recipients** screens save config but **do not drive the pipeline**.

---

## 2. The decision (locked with the user)

Replace the funnel with a **keyword-string-driven RSS pipeline**:

1. The user fills the **Manage Keywords** table per feed (Asset / Indication /
   Trial Acronym / Company / Other; Priority; Group).
2. On **Save Changes**, each keyword **row** is compiled into a **Google News RSS
   Search** query (AND across a row's columns, OR within a cell).
3. That query becomes a feed URL: `https://news.google.com/rss/search?q=<query>`.
4. A scheduled job fetches those RSS feeds → the query *is* the relevance filter,
   so **the 3-stage funnel is removed**.
5. **Keep ONE light AI pass** per article: summary, category, entities — plus a
   cheap `relevant` yes/no as a safety net. No funnel, no Stage A/B/C.

**Confirmed choices:** Keep one light AI pass (not zero AI). Use **Google News
RSS Search** (Google Alerts has no API — do NOT attempt browser automation).

**FreshRSS is retired** — it is a PHP app, nothing is portable; pharma_ci builds
and fetches its own RSS URLs. Stop depending on it.

---

## 3. Target architecture

```
Manage Keywords table (per feed: MASH / AUD / ALD)
  │  [Save Changes]
  ▼
Query Builder  — each KeywordRule row → one Google News RSS search query/URL
  ▼
fetch_feed(feed_key)  (Celery, scheduled + on-demand)
  → GET each Google News RSS URL → parse items → URL-dedupe
  → create RawDocument + Article (feed_key set, priority = the row's priority)
  ▼
fetch_full_text  (existing — trafilatura full-article fetch)
  ▼
enrich_article  (ONE OpenAI call: summary, event_type, entities, key_facts,
                  + relevant:bool — if false, article is hidden)
  ▼
Postgres → /feed API → News UI
```

Key simplifications vs today:
- **Indication is known at fetch time** = the feed being fetched. No LLM guess.
- **Priority comes from the keyword row** the user set — not from the LLM.
- No Stage A/B/C. No FreshRSS. No 1000-source crawl.

---

## 4. What gets REMOVED / retired

- `workers/filter_tasks.py` — the Stage A/B/C funnel (delete or stop including it).
- `workers/crawl_tasks.py` — `dispatch_crawl_batch` / `crawl_source` 1000-source
  crawl (retire; `fetch_full_text` stays — it moves to the new flow).
- FreshRSS: `scripts/seed_freshrss_source.py`, `scripts/seed_keywords.py` (the flat
  `keywords` table), `scripts/seed_sources.py` (1000 sources) — drop from the
  `init` command in `docker-compose.yml`. The FreshRSS container can be stopped;
  the `docker network connect` hack is no longer needed.
- The flat `keywords` table and `Keyword` model — superseded by `keyword_rules`.

Keep: `crawler/fetcher.py` (full-text), `fetch_full_text` task, `enrich_tasks.py`
(simplified), `app/llm.py`, all feed-config models/APIs, the whole `src/news/` UI.

---

## 5. What gets BUILT / CHANGED

| Area | Change |
|---|---|
| `app/query_builder.py` | NEW — keyword rules → Google News RSS query + URL |
| `articles` table | ADD `feed_key`, `keyword_priority`, `keyword_group` columns |
| `workers/feed_fetch_tasks.py` | NEW — `fetch_feed(feed_key)` task |
| `workers/celery_app.py` | Beat: schedule `fetch_feed` per feed; drop old crawl |
| `workers/enrich_tasks.py` | Simplify; add `relevant` gate; indication = feed_key |
| `app/api/feed_config.py` | ADD `POST /feeds/{key}/fetch` (the "Update feed" action) |
| `app/api/feed.py` | Filter `_feed_rows` on `Article.feed_key` (not the LLM indication) |
| `src/news/FeedPage.tsx` | Wire "Update feed" menu item → `POST /feeds/{key}/fetch` |
| `src/news/KeywordsPage.tsx` | (Nice-to-have) preview the built query per row |

---

## 6. DETAILED TODO — build order

### Phase 1 — Query builder + article schema
- [ ] **1.1** Create `pharma_ci/app/query_builder.py`:
  - `build_query(terms: dict[str, list[str]]) -> str` — for each non-empty column
    list, make `(\"t1\" OR \"t2\")`; join columns with a space (Google News = AND).
  - `google_news_rss_url(query: str, recency_days: int | None = 14) -> str` —
    `https://news.google.com/rss/search?q=<urlencoded query + " when:Nd">&hl=en-US&gl=US&ceid=US:en`.
  - `feed_queries(db, feed_key) -> list[dict]` — read every `KeywordRule` for the
    feed (all tabs), return `[{rule_id, query, rss_url, priority, group_no}]`.
    Skip rows whose `terms` are all empty.
- [ ] **1.2** Add columns to `Article` (`app/models/article.py`): `feed_key`
  (String 32, indexed, nullable), `keyword_priority` (String 16, nullable),
  `keyword_group` (Integer, nullable). Create `scripts/add_article_columns.py`
  using `ALTER TABLE articles ADD COLUMN IF NOT EXISTS ...`; add it to the `init`
  command in `docker-compose.yml`.

### Phase 2 — The fetch task
- [ ] **2.1** Create `pharma_ci/workers/feed_fetch_tasks.py` with task
  `fetch_feed(feed_key)`:
  - `feed_queries(db, feed_key)` → for each query: `httpx.get(rss_url)` →
    `feedparser.parse`.
  - For each entry: resolve `link`; `url_hash` dedupe vs `raw_documents`; skip dups.
  - Create a `RawDocument` (extracted_text = entry summary/title;
    `extraction_status = pending`) AND an `Article` (`feed_key` = feed_key,
    `keyword_priority` = query priority, `keyword_group` = group, `status =
    processing`, `title` = entry title, `url` = link). Capture the publisher from
    the RSS `<source>` tag (`entry.get('source', {})...`) — store it (e.g. on
    `Article.author` or a new `publisher` field) so the UI's "Posted on …" works.
  - Chain: `fetch_full_text.delay(raw_doc_id)`.
- [ ] **2.2** `fetch_full_text` (`workers/crawl_tasks.py`): after updating the
  RawDocument text, **copy** the text to `Article.cleaned_text`, then chain
  `enrich_article.delay(article_id)` — NOT `filter_stage_a_keyword`.
- [ ] **2.3** `workers/celery_app.py`: beat schedule — `fetch_feed` for each of
  MASH / AUD / ALD every 30 min (stagger them). Remove the old
  `dispatch-crawl-batch` and `check-source-health` entries. Update the `include`
  list: add `workers.feed_fetch_tasks`, remove `workers.filter_tasks`.

### Phase 3 — Simplify enrichment, drop the funnel
- [ ] **3.1** `workers/enrich_tasks.py` `enrich_article`: keep the OpenAI call,
  but — indication = the article's `feed_key` (don't ask the LLM); priority =
  `article.keyword_priority` (don't compute from rules). The LLM returns:
  headline, summary, key_facts, event_type, companies, products, molecules,
  competitive_implications, recommended_action, **`relevant` (bool)**.
- [ ] **3.2** In `app/llm.py` `enrich()`: add `relevant` to the prompt + output
  ("is this article genuinely about the feed's topic — true/false").
- [ ] **3.3** In `enrich_article`: if `relevant` is false → `article.status =
  ArticleStatus.filtered_out` (hidden from the feed). Else `processed`.
- [ ] **3.4** Stop using `filter_tasks.py` — remove its import from
  `celery_app.py`. The file can be deleted.

### Phase 4 — Feed API + UI wiring
- [ ] **4.1** `app/api/feed.py` `_feed_rows`: filter on `Article.feed_key ==
  indication` instead of `ArticleAIAnalysis.indications.any(...)`. Keep excluding
  `filtered_out`. (Articles still join `ArticleAIAnalysis` for summary/headline.)
- [ ] **4.2** `app/api/feed_config.py`: add `POST /feeds/{feed_key}/fetch` →
  enqueues `fetch_feed.delay(feed_key)`; returns `{queued, task_id}`.
- [ ] **4.3** `src/news/api.ts`: add `fetchFeed(feedKey)`.
- [ ] **4.4** `src/news/FeedPage.tsx`: the **"Update feed"** settings-menu item →
  call `fetchFeed`; show a toast/"queued" state. (It is currently a "Soon" stub.)
- [ ] **4.5** (Optional) `KeywordsPage.tsx`: when a row is saved, also trigger a
  fetch; and show the built query string under each row ("Searches: …").

### Phase 5 — Retire old system + seed + verify
- [ ] **5.1** `docker-compose.yml` `init` command: remove `seed_sources.py`,
  `seed_keywords.py`, `seed_freshrss_source.py`; keep `create_feed_tables.py`,
  `seed_weights.py` (optional), `seed_alert_topics.py`. Add `add_article_columns.py`.
- [ ] **5.2** Create `scripts/seed_keyword_rules.py` — a few starter `KeywordRule`
  rows per feed (MASH/AUD/ALD) so feeds aren't empty on first run. Add to `init`.
- [ ] **5.3** Clear old data: `TRUNCATE raw_documents, articles,
  article_ai_analysis, article_filter_log, alerts ... CASCADE`.
- [ ] **5.4** Rebuild: `docker compose build && docker compose up -d`.
- [ ] **5.5** Verify end-to-end (section 8).
- [ ] **5.6** Stop the FreshRSS container; it is no longer used.

---

## 7. Known risks & mitigations

- **Google News RSS rate-limits server-side fetchers.** WorldMonitor earlier saw
  `both-failed` on `news.google.com`. Mitigations: modest cadence (30–60 min),
  Celery retries with backoff, a realistic browser `User-Agent`, and — if needed —
  route through a relay/proxy. **This is the main risk; test fetch reliability early.**
- **Google News `<link>` is a redirect.** `crawler/fetcher.py::resolve_url`
  already unwraps `google.com/url`; the `news.google.com/rss/articles/…` encoded
  form may not resolve cleanly — full-text then falls back to the RSS snippet.
  Acceptable.
- **Query length** — Google News search has limits; keep **one query per keyword
  row** (already the design) so each stays short.
- **Fuzzy matching** — Google News search is not exact; the AI `relevant` gate is
  the safety net for off-topic results.

---

## 8. How to verify it works (end-to-end)

1. Open the app (port 3000) → a feed → **Feed settings → Manage keywords**.
2. Add a row, e.g. Asset `Resmetirom`, Indication `MASH`; Save changes.
3. **Feed settings → Update feed** (or wait for the schedule).
4. Backend: `fetch_feed` builds `https://news.google.com/rss/search?q=("Resmetirom") ("MASH")…`,
   fetches it, creates articles, enriches them.
5. Within ~1–2 min the feed shows real Resmetirom/MASH news with AI summaries.
6. DB check: `SELECT feed_key, status, COUNT(*) FROM articles GROUP BY 1,2;`

---

## 9. Key files reference

- `pharma_ci/app/models/feed_config.py` — `KeywordRule` (the keyword table source).
- `pharma_ci/app/api/feed_config.py` — keyword-rules / recipients / alert-criteria API.
- `pharma_ci/crawler/fetcher.py` — `fetch_and_extract` full-article fetch (reuse).
- `pharma_ci/workers/crawl_tasks.py` — `fetch_full_text` (reuse, re-chain).
- `pharma_ci/workers/enrich_tasks.py` — `enrich_article` (simplify).
- `pharma_ci/app/llm.py` — OpenAI calls (`OPENAI_API_KEY`, `OPENAI_MODEL` in `.env`).
- `src/news/` — the whole News UI (Home / Feed / Article / Keywords / Criteria / Recipients).
- Backend rebuild: `cd pharma_ci && docker compose build && docker compose up -d`.
- Containers run a built image (no bind mount) — **rebuild after backend edits**.

---

## 10. Out of scope for this rebuild (note, don't do now)

- Wiring **Alert Criteria** to actually gate alert generation, and **Recipients**
  to email delivery (no SMTP yet).
- Production hardening: auth, secrets, deployment (the `OPENAI_API_KEY` was once
  pasted in chat — rotate it).

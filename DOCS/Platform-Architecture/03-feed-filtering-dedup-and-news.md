# Feed, Filtering, Relevance & the News Reader
> As of 2026-06-18. Part of the PharmaPulse CI Platform Architecture handbook.

## In one paragraph (plain English)
This is the part of the platform that takes the raw articles we pull off the web and decides which ones are actually worth a competitive-intelligence (CI) analyst's time, then shows the survivors in a clean, readable news feed. Think of it as a series of progressively finer sieves: first a cheap keyword sieve throws out obvious junk, then a smart AI sieve double-checks that what's left is genuinely on-topic, then a "same-story detector" collapses the five outlets all reporting the same FDA decision into one item. What comes out the other end is the "News" experience — one feed per disease area, newest first, each story carrying an AI headline, a "so what" line, and a materiality score so the most important developments rise to the top.

## Why it exists
A pharma CI team monitoring a disease like MASH (a fatty-liver disease) gets buried. A single keyword search on Google News for "MASH" returns army-comedy reruns, mashed-potato recipes, and stock-trading hot takes alongside the genuine FDA approvals and trial readouts. If we showed analysts the raw firehose, they'd quit. The job of this subsystem is to deliver **signal, not volume**: drop the noise, keep each real story exactly once, rank it by how much it actually matters to the business, and present it so a busy scientist can scan a feed in minutes and not miss anything material.

## How it works, step by step
The journey of one article from the open web to the reader's screen is a five-stage funnel. The first two stages happen during **ingestion** (covered in detail in the Data Ingestion chapter); this chapter owns everything from the keyword gate onward.

```
  Google News RSS  +  FreshRSS publisher feeds   (the two ingestion paths)
            │
            ▼
   ┌──────────────────────────────────────────────────────────────┐
   │ STAGE 1 — KEYWORD GATE (cheap, instant, no AI)                │
   │   blocked publisher? → DROP                                    │
   │   trusted-source allowlist on & not trusted? → DROP           │
   │   exclude_keyword hit? → DROP   (runs BEFORE include)         │
   │   include_keywords set but none hit? → DROP                   │
   │   older than recency window? → DROP                           │
   │   survivors become an Article row (status = new)              │
   └──────────────────────────────────────────────────────────────┘
            │
            ▼
   ┌──────────────────────────────────────────────────────────────┐
   │ STAGE 2 — LLM RELEVANCE GATE + ENRICHMENT  (enrich_article)  │
   │   ask the 'collation' AI model: relevant true/false?         │
   │   relevant=false AND ai_relevance_enabled → status=filtered_out│
   │   otherwise → write article_ai_analysis, status=processed     │
   │   (headline, summary, event_type, priority, materiality, …)  │
   └──────────────────────────────────────────────────────────────┘
            │
            ▼
   ┌──────────────────────────────────────────────────────────────┐
   │ STAGE 3 — SEMANTIC DEDUP  (generate_embedding)               │
   │   embed the AI summary; compare to recent same-feed stories   │
   │   cosine similarity ≥ 0.88 → status=duplicate, duplicate_of=X │
   └──────────────────────────────────────────────────────────────┘
            │
            ▼
   ┌──────────────────────────────────────────────────────────────┐
   │ STAGE 4 — FEED READ  (_feed_rows in feed.py)                 │
   │   show feed members, EXCEPT filtered_out and duplicate;       │
   │   apply the active view's criteria + the muted shelf          │
   └──────────────────────────────────────────────────────────────┘
            │
            ▼
   STAGE 5 — UI  (NewsApp → FeedPage → ArticlePage)
```

Walking it stage by stage:

1. **Fetch.** Two workers pull articles. `fetch_feed` ([feed_fetch_tasks.py](pharma_ci/workers/feed_fetch_tasks.py)) hits Google News' RSS (Really Simple Syndication — a standard machine-readable news format) search, built from the analyst's keyword rules. `fetch_publisher_feed` ([freshrss_fetch_tasks.py](pharma_ci/workers/freshrss_fetch_tasks.py)) pulls the unread stream from FreshRSS (a self-hosted feed reader that aggregates curated publisher feeds and Google Alerts).

2. **Keyword gate.** Each candidate runs through the cheap filters in [filtering.py](pharma_ci/app/filtering.py), in this exact order: blocked publisher → trusted-source allowlist → **exclude keywords (checked before include)** → required-topic include keywords → recency. The order matters: a word on the exclude list kills the article even if it also matches an include word. Matching is **word-bounded** via `_keyword_hit`, which reuses `_term_pattern` from [query_builder.py](pharma_ci/app/query_builder.py) — so `MASH` matches `"MASH treatment"` and `"(MASH)"` but NOT `"GoulasMASHi"`. Survivors are saved as `Article` rows with `status = new` and an enrichment task is queued.

3. **LLM relevance gate + enrichment.** `enrich_article` in [enrich_tasks.py](pharma_ci/workers/enrich_tasks.py) calls `llm_enrich` ([llm.py](pharma_ci/app/llm.py)), which uses the **`collation`** AI profile. The model returns a structured analysis AND a `relevant: true/false` verdict. If the feed's `ai_relevance_enabled` toggle is on AND the model says `relevant=false`, the article is flipped to `status = filtered_out` (reason `llm_relevance_false`) and never appears. Otherwise the task writes an `ArticleAIAnalysis` row (headline, summary, key facts, event type, companies, products, priority, materiality, the "so what") and sets `status = processed`. Crucially, **missing relevance defaults to `True`** ([llm.py:453](pharma_ci/app/llm.py)) — we'd rather show a borderline article than hide an on-topic one because the model dropped a field.

4. **Semantic dedup.** Once enriched, `generate_embedding` ([enrich_tasks.py](pharma_ci/workers/enrich_tasks.py)) turns the AI **summary** (not the raw body) into an embedding (a list of numbers capturing meaning), then `find_semantic_duplicate` ([dedup.py](pharma_ci/app/dedup.py)) compares it to recent same-feed stories. If cosine similarity ≥ `0.88`, the **newer** article is marked `status = duplicate` and pointed at the earlier one via `duplicate_of`. Embedding the summary (not the body) is the trick that makes this work: five outlets write five different bodies about the same FDA action but produce nearly identical AI summaries.

5. **Feed read.** When the reader opens a feed, `_feed_rows` ([feed.py](pharma_ci/app/api/feed.py)) does an INNER JOIN from `Article` to `ArticleAIAnalysis` (so un-enriched rows are invisible), then explicitly drops `filtered_out` and `duplicate` rows. It applies the active **view** criteria and the **muted shelf**, sorts newest-first by true event date, and attaches each story's "also reported by" duplicates.

6. **UI.** [NewsApp.tsx](src/news/NewsApp.tsx) routes between Home, Feed, and Article. [FeedPage.tsx](src/news/FeedPage.tsx) renders the list with materiality badges, priority pills, and the lens (view) selector; [ArticlePage.tsx](src/news/ArticlePage.tsx) shows the full analysis with a master/detail rail.

## Key components & files

| Component | What it does | Where it lives (file) |
| --- | --- | --- |
| Keyword gate helpers | `has_excluded_keyword`, `has_included_keyword`, `is_blocked_publisher`, `is_stale`, `is_allowed_publisher`; loads per-feed config; word-bounded `_keyword_hit` | [filtering.py](pharma_ci/app/filtering.py) |
| Word-boundary regex | `_term_pattern` — the case-insensitive, alphanumeric-bounded matcher shared by the filter and the keyword-rule matcher | [query_builder.py](pharma_ci/app/query_builder.py) |
| LLM relevance + enrichment | `enrich` (the `collation` profile) — returns the `relevant` verdict plus the full structured analysis; degrades to heuristics with no key | [llm.py](pharma_ci/app/llm.py) |
| Enrichment task | `enrich_article` — runs the LLM, gates on relevance, writes `ArticleAIAnalysis`, scores priority/materiality, may raise an alert | [enrich_tasks.py](pharma_ci/workers/enrich_tasks.py) |
| Embedding + dedup task | `generate_embedding` — embeds the AI summary then runs Level-3 dedup | [enrich_tasks.py](pharma_ci/workers/enrich_tasks.py) |
| Semantic dedup | `find_semantic_duplicate`, `mark_duplicate` — cosine-similarity clustering at threshold 0.88, 14-day window | [dedup.py](pharma_ci/app/dedup.py) |
| Priority engine | `score_article` — sums the weights of matched rules into a 0–100 score and a High/Med/Low band; keyword priority is a floor | [priority.py](pharma_ci/app/priority.py) |
| Materiality engine | `score` — transparent event-weight × priority + tier/subject nudges; `is_subject`, `is_administrative`, `derive_content_type`, `derive_source_tier`, `tag_indications` | [materiality.py](pharma_ci/app/materiality.py) |
| Feed API | `_feed_rows`, `feed_home`, `feed_detail`, `duplicates_for`, view + mute conditions | [feed.py](pharma_ci/app/api/feed.py) |
| Feed-config API | recipients, keyword rules, alert criteria, per-feed pipeline **stats** (fetched/kept/filtered), on-demand **fetch** trigger | [feed_config.py](pharma_ci/app/api/feed_config.py) |
| Filter-config API | read/write a feed's include/exclude keywords, blocked publishers, recency, AI-relevance toggle | [filter_config.py](pharma_ci/app/api/filter_config.py) |
| Feed views + mutes API | saved "lens" views and the non-destructive muted shelf | [feed_views.py](pharma_ci/app/api/feed_views.py) |
| Articles API | single-article detail with AI analysis, entities, dedup cluster; on-demand full-text fetch; **mark-irrelevant**; audit trail | [articles.py](pharma_ci/app/api/articles.py) |
| Dedup review API | `/dedup/clusters` — human review of dedup decisions, largest clusters first | [dedup_review.py](pharma_ci/app/api/dedup_review.py) |
| Membership read-path | `feed_membership_clause` — the flag-switched accessor that decides feed membership | [membership.py](pharma_ci/app/membership.py) |
| News reader shell | view router across Home / Feed / Article / settings screens | [NewsApp.tsx](src/news/NewsApp.tsx) |
| Feed list page | the per-feed news list, lens selector, row-level mute, "Update feed" | [FeedPage.tsx](src/news/FeedPage.tsx) |
| Article page | full analysis, dedup cluster, mark-irrelevant, on-demand full-text, comments, CI-skill .docx | [ArticlePage.tsx](src/news/ArticlePage.tsx) |
| Filter page | the in-app editor for the keyword gate + AI-relevance toggle | [FilterPage.tsx](src/news/FilterPage.tsx) |
| Keywords page | the per-feed keyword-rule table that drives discovery | [KeywordsPage.tsx](src/news/KeywordsPage.tsx) |
| Coverage page | the tick UI that edits a view's criteria (content types, event types, tiers, priority, min-materiality, recency) | [CoveragePage.tsx](src/news/CoveragePage.tsx) |
| Muted shelf page | the auditable, reversible suppression list | [MutedShelfPage.tsx](src/news/MutedShelfPage.tsx) |
| Sources page | the registry of monitored URLs/publishers | [SourcesPage.tsx](src/news/SourcesPage.tsx) |
| News API client | the typed front-end client mirroring all the above endpoints | [api.ts](src/news/api.ts) |

## Key concepts & terms
- **Funnel / pipeline** — the staged sequence each article passes through: fetch → keyword gate → LLM relevance → dedup → feed read → UI.
- **Keyword gate** — the cheap, no-AI filter (exclude/include keywords, blocked publishers, recency) applied at ingestion in [filtering.py](pharma_ci/app/filtering.py).
- **Exclude before include** — the ordering rule: an exclude-keyword hit drops the article even if an include keyword also matches. Used to kill homonym noise (see gotchas).
- **Word-bounded match** — a keyword only matches as a whole word/token, so `MASH` won't match inside `GoulasMASHi`.
- **Relevance gate** — the LLM (`collation` profile) safety-net verdict `relevant: true/false`; only drops an article when `ai_relevance_enabled` is on for that feed.
- **`collation` profile** — the AI model configuration (in the `ai_model_configs` table) that runs on *every* article for relevance + enrichment. Distinct from the `alert` profile (alert generation) and `scrape` profile (link extraction).
- **Enrichment** — the structured AI analysis written to `ArticleAIAnalysis`: headline, summary, key facts, event type, entities, priority, materiality, "so what".
- **Article status** — `new` → `processing` → `processed` (visible), or `filtered_out` (relevance-gated, hidden), or `duplicate` (a dedup copy, hidden), or `failed`.
- **Semantic dedup (Level 3)** — collapsing paraphrased re-tells of the same story using embedding similarity (threshold 0.88), on top of Level 1 (URL hash) and Level 2 (content hash) done at ingest.
- **Embedding** — a numeric fingerprint of meaning; here computed from the AI summary so cross-outlet rewrites cluster tightly.
- **Materiality** — a transparent 0–100 importance score from [materiality.py](pharma_ci/app/materiality.py); the badge on each feed row. Driven by visible rules, not a black box.
- **Priority** — a separate High/Med/Low/Ignore band from [priority.py](pharma_ci/app/priority.py); the keyword-rule priority the analyst set is a *floor*.
- **subject_match** — whether the feed's topic is the article's actual subject vs. a passing mention (e.g. a myeloma trial that merely *excludes* "alcohol abuse"). `False` is the heaviest materiality cut (−45).
- **View / lens** — a named, saved set of filter criteria over a feed (e.g. "Leadership brief", "Deep monitoring"). The default view shapes what the feed shows.
- **Muted shelf** — a reversible, audited suppression list (mute an article, a source, or an event type) — the "never blindsided" insurance.
- **Feed membership** — which feed(s) an article belongs to. Today read from the scalar `Article.feed_key` column (see the red-herring note).

## How it connects to the rest of the platform
- **Upstream — Ingestion & Scraping:** the two fetch workers ([feed_fetch_tasks.py](pharma_ci/workers/feed_fetch_tasks.py), [freshrss_fetch_tasks.py](pharma_ci/workers/freshrss_fetch_tasks.py)) and the on-demand crawler create the `Article` rows this subsystem filters. The **keyword rules** ([KeywordsPage.tsx](src/news/KeywordsPage.tsx) → [feed_config.py](pharma_ci/app/api/feed_config.py)) drive *discovery* (the Google News query) AND, via `strings_route_content`, route scraped content too.
- **The AI layer:** relevance + enrichment use the `collation` profile in [llm.py](pharma_ci/app/llm.py); the model choice is managed on the AI Settings page. Embeddings feed semantic search as well as dedup.
- **Downstream — Alerts:** during enrichment, `_maybe_create_realtime_alert` can raise a *pending-review* alert for high-impact events; nothing is ever auto-sent — a reviewer approves it, which delivers over email + Slack. The daily 07:00 UTC `run_newsletter_digest` bundles the last 24h of processed articles into a review-queue digest.
- **Downstream — Entities, Landscape, Brief, RAG:** `tag_indications` and the `article_feeds`/`content_indications` membership feed the indication tagging used by the competitive-landscape views, analytics, the leadership brief, and retrieval-augmented generation (RAG).
- **Cross-cutting — Entitlements:** the feed APIs are tenant-scoped — a caller only sees feeds (indications) they're entitled to.

## Current state, gotchas & risks

**RED HERRING — do not "fix" these.** Feed membership is controlled by the `INGEST_NM_EXPAND` flag ([config.py](pharma_ci/app/config.py), default **OFF**). With it OFF, every read path uses the scalar `Article.feed_key` column — this is the live, correct behavior. The `article_feeds` membership plane and the `feature_flags` table being **empty is expected**, not a bug. `feed_membership_clause` ([membership.py](pharma_ci/app/membership.py)) and the dedup same-feed scope ([dedup.py](pharma_ci/app/dedup.py)) both branch on this flag; with it off they read the scalar column and the empty `article_feeds` table is never consulted. `attach_article_to_feeds` is explicitly **"NOT YET WIRED"** and writes no production rows. Treat all the `article_feeds`/PROMOTE/DERIVE machinery as a dormant, unit-tested expansion path, not active code.

**The June 2026 relevance collapse.** Switching the `collation` profile to DeepSeek collapsed the relevance pass-rate from ~95% to ~30% — most genuine articles started getting `relevant=false` and silently `filtered_out`. The funnel was working as designed; the *model* became too strict. This is the platform's single biggest fragility: **the AI relevance gate is only as good as the model behind the `collation` profile**, and a model swap can starve every feed at once with no code change. The escape hatch exists per-feed: turning **`ai_relevance_enabled` OFF** ([FilterPage.tsx](src/news/FilterPage.tsx)) makes the keyword rules the only filter and the LLM can never drop an article.

**Bare-acronym homonyms.** Include-keywords like `MASH`, `AUD`, `ALD` are short and collide: `MASH` (the comedy), `AUD` (Australian dollars, "AUDio"), `ALD` (a surname). Even with word-boundary matching they pull in junk. The fix was **targeted exclude_keywords**, exploiting the exclude-before-include ordering — add the noise terms to the exclude list and they're dropped before the include check ever runs. Note also that the **discovery-side** matcher `_term_hits` ([query_builder.py](pharma_ci/app/query_builder.py)) skips terms shorter than 4 chars for the same reason; the filter-side `_keyword_hit` does NOT have that length floor, so a 3-letter include keyword *will* be honored in the gate.

**A worked example (why ordering and defaults matter).** Article titled *"M\*A\*S\*H reunion special draws ratings — Madrigal stock dips"* surfaces in the MASH feed:
1. Keyword gate: not a blocked publisher, not stale. `exclude_keywords` contains `reunion` → **DROP** at the exclude check, before include is even tested. Correct.
2. If `reunion` weren't excluded, `include_keywords=[MASH, resmetirom, Madrigal]` would match "Madrigal" → it survives the gate.
3. LLM relevance gate: the `collation` prompt explicitly sets `relevant=false` for stock/valuation commentary "even when the indication or a drug name appears" → **filtered_out**. Defense in depth.
4. If the model returned no `relevant` field at all, it defaults to `True` → the article would show. That fail-open default is deliberate (don't hide on-topic news on a model hiccup) but is exactly why a *too-strict* model and a *fail-open* default can coexist and still produce surprising results.

**Other honest notes.**
- **INNER JOIN to enrichment** in `_feed_rows`: an article with no `ArticleAIAnalysis` row is invisible in the feed regardless of status — so if the enrich queue backs up, new articles don't appear until enriched.
- **Default view drops mention-only:** the default "on-topic" view sets `exclude_mention_only`, which drops rows with `subject_match=False`. A genuine but tangential mention can be hidden in the default lens; "Deep monitoring" shows it.
- **Dedup keeps the *newer* as the duplicate.** The earlier article is the primary; the cluster's "also reported by" is just `WHERE duplicate_of = primary`. Dedup is **same-feed and 14-day-windowed** — the same story resurfacing weeks later, or appearing in a different feed, won't be collapsed.
- **Materiality vs. priority are two different numbers.** Materiality (the badge) is event-weight-driven; priority (the pill) is rule-sum-driven. They can disagree, which confuses people; both are intentional and tunable.
- **`is_administrative` override:** equity grants, 10b5-1 plans, "inducement" filings are title-matched and forced to `event_type=administrative` (materiality 5) even if the LLM called them material.
- **mark-irrelevant is soft + a label:** it sets `filtered_out` and records a `ReviewAction(reject)` for the eval harness — it's reversible at the DB level and doubles as training data.
- **On-demand full-text fetch:** opening a snippet-only article triggers one stealth fetch ([articles.py](pharma_ci/app/api/articles.py) `fetch_article_fulltext`); if the publisher paywalls/blocks, the snippet is kept.

## What to know for the tech meeting
- **"Our funnel is five sieves: keyword gate, AI relevance, dedup, view filters, UI."** Be ready to name the order and that the keyword gate is cheap/no-AI and runs first at ingestion.
- **"Exclude keywords run *before* include keywords, on purpose."** That ordering is how we kill homonym noise (M\*A\*S\*H, AUDio) without losing real hits.
- **"The AI relevance gate is the `collation` profile — and it's our biggest single point of failure."** Mention the June 2026 DeepSeek incident (~95%→~30% pass-rate) and the per-feed `ai_relevance_enabled` kill-switch. Likely question: *"How do we monitor relevance pass-rate?"* — orientation: the per-feed `/stats` endpoint exposes fetched/kept/filtered counts ([feed_config.py](pharma_ci/app/api/feed_config.py)); there is no automatic alarm on a pass-rate cliff yet.
- **"Dedup works on the AI summary, not the raw text, at 0.88 similarity, same-feed, 14-day window."** Likely question: *"Why summary embeddings?"* — because five outlets write five bodies but near-identical summaries.
- **"`article_feeds` and `feature_flags` being empty is expected — `INGEST_NM_EXPAND` is off and we read the scalar `feed_key`."** Pre-empt the "are these empty tables a bug?" question; they're a dormant expansion plane.
- **"Materiality and priority are two separate, transparent scores — no black box."** Be ready to explain the −45 `subject_match=False` cut and the `administrative` demotion.
- **"Nothing is auto-sent."** Alerts and the daily digest land in a human review queue; approval delivers to email + Slack.
- Likely question: *"What if the enrich queue backs up?"* — orientation: the feed INNER-JOINs enrichment, so new articles are invisible until enriched; the queue is intentionally low-concurrency (~4) because each task costs an LLM call.
- Likely question: *"Can the model hide good news silently?"* — orientation: yes if it returns `relevant=false`, but missing/absent verdicts fail-open to `True`, and `mark-irrelevant`/muted-shelf give humans reversible overrides with an audit trail.
- Likely question: *"How do users tune all this without a deploy?"* — orientation: the Filter, Keywords, Coverage, Muted-shelf and Trusted-sources pages write config rows that the next ingestion/read cycle picks up; feeds are registry-driven so onboarding a new indication needs no code change.

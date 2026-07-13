# Data Ingestion & Scraping Engine
> As of 2026-06-18. Part of the PharmaPulse CI Platform Architecture handbook.

## In one paragraph (plain English)
This is the part of PharmaPulse that goes out onto the open internet and **brings the news in**. Around the clock, robots ("workers") visit company press-release pages, pharma news sites, clinical-trial registries, and regulator websites, and pull back anything new. They do this *politely* — pausing between requests and disguising themselves as ordinary web browsers — so the sites don't block us. Each fresh item (a news story, a trial update, a regulatory filing) is cleaned up, its full text grabbed, its publication date verified, and it's saved as a row in our database, ready for the next stage (AI relevance scoring, covered in Chapter 3). Think of it as a tireless team of research assistants who read 1,000 websites every half-hour and clip out only what's new.

## Why it exists
Competitive intelligence ("CI" — knowing what rivals, regulators, and trials are doing) lives in thousands of scattered places: a small biotech's investor-relations page, a Korean pharma company's press board, ClinicalTrials.gov, the FDA newsroom, trade outlets like *Endpoints* and *FiercePharma*. No human can watch all of them in real time. This subsystem replaces that impossible manual job: it watches **~1,000 sources** continuously, catches new items within minutes-to-hours of publication, and feeds them into the pipeline — so the founder's customers see "what happened today in my disease area" instead of finding out days later.

The hard part isn't *reading* a web page — it's reading a thousand of them, every hour, **without getting blocked**. Most modern news and pharma sites actively fight robots. A large chunk of this code exists purely to look human enough to get through.

## How it works, step by step

There are **three discovery paths** that all converge on the same database tables, then a shared **full-text fetch** stage, then a hand-off to enrichment (Chapter 3).

### The big picture (ASCII pipeline)

```
                        WHERE SOURCE URLS COME FROM
   ┌──────────────────────────────────────────────────────────────────────┐
   │  • sources table (the ~1000 monitored sites; seeded from the user's    │
   │    bookmarks via scripts/import_bookmarks.py)                          │
   │  • Keyword rules → Google News RSS queries (app/query_builder.py)      │
   │  • Publisher RSS catalogue → FreshRSS (config/publisher_feeds.opml)    │
   │  • API connectors for CT.gov / openFDA / PubMed / SEC EDGAR            │
   └──────────────────────────────────────────────────────────────────────┘
                                     │
        ┌────────────────────┬───────┴────────────┬────────────────────────┐
        ▼                    ▼                    ▼                          ▼
  PATH A: FreshRSS     PATH B: Google News   PATH C: Listing crawl     (API connectors,
  publisher feeds      RSS keyword queries   of company news pages      called inside Path C)
  (PRIMARY, every      (SUPPLEMENTARY,       (the ~1000-URL monitor,    CT.gov / openFDA /
   5-20 min)            every 2h / 15 min)    every 30 min, stealth)    PubMed / SEC EDGAR
        │                    │                    │                          │
        │  fetch_publisher_  │  fetch_feed()      │  run_listing_crawl()     │  fetch_recent_
        │  feed() /          │                    │  (stealth_fetch +        │  trials() etc.
        │  fetch_all_feeds() │                    │   CSS→heuristic→LLM)     │
        ▼                    ▼                    ▼                          ▼
   ┌──────────────────────────────────────────────────────────────────────┐
   │  THE FETCH-TIME GATES (run on every candidate, in every path):        │
   │   1. URL dedup  (url_hash — seen this exact link before? skip)         │
   │   2. blocked-publisher / trusted-source allowlist filters             │
   │   3. exclude-keyword filter                                           │
   │   4. include-keyword GATE (the "keyword strings" — must mention a      │
   │      tracked drug/disease; see Chapter 3 hand-off)                    │
   │   5. recency / freshness gate (drop anything too old)                 │
   └──────────────────────────────────────────────────────────────────────┘
                                     │  (survivors)
                                     ▼
                  Write RawDocument + Article rows
                  (Article.status = "processing")
                                     │
                                     ▼
              fetch_full_text()  ── crawler/fetcher.py ──┐
              • resolve Google redirect to real publisher │
              • stealth-fetch the REAL article page       │ escalates HTTP → browser → proxy
              • trafilatura extracts the whole body       │
              • VERIFY the article's true date from the   │  (commit 4f39658)
              •   page; drop if outside recency window    │
                                     │
                                     ▼
                       enrich_article()  →  Chapter 3
                  (DeepSeek/LLM relevance + feed reading)
```

### Path A — FreshRSS publisher feeds (the PRIMARY path)
1. **FreshRSS** is a separate, self-hosted feed-reader service. It subscribes to the publisher feeds listed in [publisher_feeds.opml](pharma_ci/config/publisher_feeds.opml) (FierceBiotech, Endpoints, STAT, FDA, EMA, PR Newswire, BusinessWire, GlobeNewswire, plus CT.gov RSS feeds) and polls them on **its own internal schedule**. We don't poll those publishers directly — FreshRSS does, and we just collect what it has gathered.
2. On a Celery (background-task) schedule, [fetch_publisher_feed](pharma_ci/workers/freshrss_fetch_tasks.py) logs into FreshRSS over the **Greader API** (the "Google Reader" protocol, the most widely-supported self-hosted feed protocol) and pulls up to **500 unread entries** from the *global* stream.
3. For each entry it runs the fetch-time gates (above) and, crucially, **keyword-matches** the entry against the user's `KeywordRule` set for that feed (via `match_entry_to_rules`). Only matched, fresh, non-excluded entries are kept.
4. Matched entries become `RawDocument` + `Article` rows and are **marked read in FreshRSS** so they're never reprocessed.

### Path B — Google News RSS keyword queries (SUPPLEMENTARY)
1. Each row in the "Manage Keywords" UI is a `KeywordRule`. [query_builder.py](pharma_ci/app/query_builder.py) compiles it into a **Google News RSS Search URL** — e.g. `("Resmetirom") ("MASH" OR "NASH") when:1d`. The `when:1d` operator tells Google "only the last day."
2. [fetch_feed](pharma_ci/workers/feed_fetch_tasks.py) walks every query URL for a feed, downloads the RSS, and runs the same fetch-time gates.
3. Here **the Google News query itself IS the relevance filter** — we only asked Google for items matching our keywords, so what comes back is already on-topic. (The old multi-stage "Stage A/B/C" funnel has been retired.)

### Path C — Listing crawl of company pages (the ~1,000-URL stealth monitor)
1. Many companies (especially small biotechs) have **no RSS feed** — just a "Press Releases" or "Newsroom" web page. For each such `Source`, [run_listing_crawl](pharma_ci/crawler/spiders/listing_spider.py) **stealth-fetches** that page (see "polite crawling" below).
2. It extracts candidate article links using a **cheapest-that-works** ladder: (a) per-source CSS selectors if configured, else (b) a generic "does this link look like a news article?" heuristic, else (c) an **LLM** (large language model) reads the page HTML and lists the article links. The LLM is the zero-config fallback for any layout.
3. Candidates run through the fetch-time gates and become `RawDocument` + `Article` rows.
4. **API connectors** are a special case of Path C. If a source URL points at ClinicalTrials.gov, openFDA, PubMed, or SEC EDGAR, we **don't scrape** the (brittle, JavaScript-heavy) search page — we call the official public **API** ([clinicaltrials.py](pharma_ci/crawler/clinicaltrials.py), [openfda.py](pharma_ci/crawler/openfda.py), [pubmed.py](pharma_ci/crawler/pubmed.py), [sec_edgar.py](pharma_ci/crawler/sec_edgar.py)) and turn each recent result into a candidate article.

### The shared full-text fetch & date-verification stage
After any path creates an `Article` (status = `processing`), [fetch_full_text](pharma_ci/workers/crawl_tasks.py) runs:
1. It calls [fetch_and_extract](pharma_ci/crawler/fetcher.py), which **resolves** any Google redirect to the real publisher URL, then **stealth-fetches the actual article page** and runs **trafilatura** to extract the whole article body (RSS only gives a one-sentence snippet).
2. If the body is rich enough (≥ 90 words) it replaces the snippet; if the page is blocked/paywalled, it keeps the snippet.
3. **Date-recency verification (commit `4f39658`):** for HTML listing-crawled articles, the listing row often had no date. So after fetching the real page, we read the article's *true* published date from the page and **drop it if it's outside the source's recency window** (default 24h). This is what makes the feed "today's news only" rather than "whatever links were on the page." RSS/Google-News items and the API connectors are exempt (already dated/filtered).
4. Survivors are handed to `enrich_article` → **Chapter 3** (LLM relevance scoring and feed routing).

## Key components & files

| Component | What it does | Where it lives (file) |
|---|---|---|
| **stealth_fetch** | The heart of polite crawling. Escalates HTTP → stealth browser → proxied browser, stopping at the cheapest tier that returns a real page. Spoofs a real Chrome fingerprint; solves Cloudflare challenges. | [crawler/stealth_fetcher.py](pharma_ci/crawler/stealth_fetcher.py) |
| **fetch_and_extract** | Fetches one real article page; extracts full text (trafilatura), PDF text (PyMuPDF), or a density-based fallback for JS investor-relations pages. Resolves Google News links. Returns the page's published date for verification. | [crawler/fetcher.py](pharma_ci/crawler/fetcher.py) |
| **human_pause / maybe_macro_pause** | The "act human" timer. Random 2-40s pauses between requests, plus a hard ceiling of 12 requests / 60s per scope (Redis-backed across all workers). | [crawler/pacing.py](pharma_ci/crawler/pacing.py) |
| **GenericParser** | Default HTML→text extractor for ~970 of 1,000 sources. trafilatura first, newspaper3k fallback, 0-1 quality score. | [crawler/parsers/generic_parser.py](pharma_ci/crawler/parsers/generic_parser.py) |
| **run_rss_crawl / RSSSpider** | Fetches a direct RSS/Atom feed, dedups by URL, writes RawDocument rows. | [crawler/spiders/rss_spider.py](pharma_ci/crawler/spiders/rss_spider.py) |
| **run_listing_crawl** | The ~1,000-URL monitor: stealth-fetch a company news page, extract links (CSS → heuristic → LLM), filter, persist. | [crawler/spiders/listing_spider.py](pharma_ci/crawler/spiders/listing_spider.py) |
| **BaseSpider + hashing helpers** | URL normalization and the two dedup keys (`url_hash`, `content_hash`). | [crawler/spiders/base_spider.py](pharma_ci/crawler/spiders/base_spider.py) |
| **API connectors** | Read CT.gov / openFDA / PubMed / SEC EDGAR through official APIs instead of scraping. | [clinicaltrials.py](pharma_ci/crawler/clinicaltrials.py), [openfda.py](pharma_ci/crawler/openfda.py), [pubmed.py](pharma_ci/crawler/pubmed.py), [sec_edgar.py](pharma_ci/crawler/sec_edgar.py) |
| **query_builder** | Compiles keyword rules into Google News RSS URLs; also the keyword **matcher** used by the FreshRSS path. | [app/query_builder.py](pharma_ci/app/query_builder.py) |
| **DOM signature** | Fingerprints a page's structure each crawl; flags a likely parser break when the structure shifts and yield drops to zero. | [app/dom_signature.py](pharma_ci/app/dom_signature.py) |
| **FreshRSS tasks** | `fetch_publisher_feed` (per-feed) and `fetch_all_feeds` (converged) pull from FreshRSS over Greader. | [workers/freshrss_fetch_tasks.py](pharma_ci/workers/freshrss_fetch_tasks.py) |
| **Google News tasks** | `fetch_feed` walks all Google News queries for a feed. | [workers/feed_fetch_tasks.py](pharma_ci/workers/feed_fetch_tasks.py) |
| **Crawl tasks** | Dispatchers (`dispatch_listing_sources`, `dispatch_rss_sources`, `dispatch_recovery_probes`), `crawl_source` (per-source lifecycle), and `fetch_full_text` (the shared full-text + date-verify stage). | [workers/crawl_tasks.py](pharma_ci/workers/crawl_tasks.py) |
| **Feed dispatcher** | Registry-driven, tier-aware dispatcher that *can* replace the hardcoded per-feed beats (behind a flag). | [workers/feed_dispatch_tasks.py](pharma_ci/workers/feed_dispatch_tasks.py) |
| **Celery app & Beat schedule** | The queue topology and the master timetable for every ingestion task. | [workers/celery_app.py](pharma_ci/workers/celery_app.py) |
| **Scrapy settings + middleware** | Per-domain rate limiting and proxy rotation for the (secondary) Scrapy engine. | [crawler/settings.py](pharma_ci/crawler/settings.py), [middleware/ratelimit_middleware.py](pharma_ci/crawler/middleware/ratelimit_middleware.py), [middleware/proxy_middleware.py](pharma_ci/crawler/middleware/proxy_middleware.py) |
| **Source model** | The `sources` table row: URL, scraping method, rate limit, proxy flags, recency config, health/DOM tracking. | [app/models/source.py](pharma_ci/app/models/source.py) |

## The Beat schedule (the timetable, in plain English)
All cadences below are real, from [celery_app.py](pharma_ci/workers/celery_app.py). Times are UTC.

| What runs | How often | Task |
|---|---|---|
| **FreshRSS publisher feeds** — MASH / AUD / ALD | Every 20 min, staggered (MASH at :05/:25/:45, AUD :10/:30/:50, ALD :15/:35/:55) | `fetch_publisher_feed` |
| **Converged FreshRSS pull** (one stream, all feeds) | Every ~20 min (:07/:27/:47) — but self-gates OFF unless `INGEST_NM_ENABLED` | `fetch_all_feeds` |
| **Google News RSS** — MASH / AUD / ALD | Every 2 hours, off-the-clock minute offsets (:17, :27, :37) | `fetch_feed` |
| **Listing crawl** (the ~1,000-URL monitor) | Every 30 min (:00, :30) | `dispatch_listing_sources` |
| **Direct RSS sources** (FiercePharma, Endpoints, FDA…) | Every 30 min (:13, :43) | `dispatch_rss_sources` |
| **Recovery probes** (re-try broken sources) | Hourly at :50 | `dispatch_recovery_probes` |
| **Source-health sweep** | Hourly at :20 | `check_source_health` |
| **(flag-on alternative)** registry dispatcher | publisher every 5 min, google every 15 min | `dispatch_due_feeds` |

> Two news-beat *layouts* exist and are **mutually exclusive**, chosen at Beat startup by the `use_feed_dispatchers` flag: the legacy 6 hardcoded MASH/AUD/ALD beats (default today) **or** two registry-driven dispatcher beats that scale to thousands of indications with no new beat. A feed is never fetched by both.

## Polite crawling — how we avoid getting blocked
This is the most important "secret sauce" of the subsystem. Four layered defenses:

1. **Stealth fetching ([stealth_fetcher.py](pharma_ci/crawler/stealth_fetcher.py)).** The old approach (plain `httpx` with a fake browser name) gets flagged instantly because the underlying network "fingerprint" screams *robot*. Instead we use Scrapling, which **impersonates a real Chrome browser** at the network level (TLS/JA3 + HTTP2 fingerprint). It escalates only when blocked:
   - **Tier 1 (`http`)** — fast, cheap curl-based fetch with a spoofed Chrome fingerprint. Handles most pages.
   - **Tier 2 (`browser`)** — a real, patched headless Chromium that runs JavaScript and can **solve Cloudflare** "are you human?" challenges. Used when Tier 1 is blocked, or forced for known-JS sources (Google News).
   - **Tier 3 (`browser_proxy`)** — Tier 2 routed through a **residential proxy pool** (a different home-broadband IP address). Last resort when even the stealth browser is blocked from our server's IP.
2. **Human pacing ([pacing.py](pharma_ci/crawler/pacing.py)).** Before each request we sleep a *weighted-random* 2-40 seconds (most pauses short, a few long) so no burst looks mechanical. A separate hard ceiling caps each "scope" (`google`, `publisher`, `freshrss`) at **12 requests per 60 seconds**, then forces a 30-60s cooldown. The counter lives in **Redis**, so the limit holds across all worker processes, not just one.
3. **Per-domain rate limiting + proxy rotation (Scrapy middleware).** For the Scrapy engine, [ratelimit_middleware.py](pharma_ci/crawler/middleware/ratelimit_middleware.py) enforces a per-domain minimum gap (a regulator can take 60/min; a fragile site only 2). [proxy_middleware.py](pharma_ci/crawler/middleware/proxy_middleware.py) routes opted-in sources through the proxy pool.
4. **Staggering.** Dispatchers fire crawls ~5 seconds apart (plus jitter), and the Google News tasks add a 0-60s upfront jitter, so the actual HTTP burst lands at a different second every cycle — defeating Google's "this fires at exactly :17 every time" detector.

## Self-healing & breakage detection
- **Recovery probes.** Normal dispatchers only crawl `active` sources, so a source that breaks once would be frozen out forever. `dispatch_recovery_probes` (hourly at :50) re-tries `degraded`/`failed` sources on an **exponential backoff** (6h → 12h → 24h … capped at 7 days). One success flips it back to `active`.
- **Health escalation.** In `crawl_source`, 2 consecutive failures → `degraded`, 5 → `failed`. A success resets the counter and heals the source.
- **DOM-change early warning ([dom_signature.py](pharma_ci/app/dom_signature.py)).** Each listing crawl fingerprints the page's structure (counts of `<a>`, `<li>`, `<article>`, `<tr>` tags, bucketed to absorb jitter). A big structural shift **with zero articles found** means the page was redesigned and the parser is silently broken → the source is degraded so a human can fix the selectors.

## Key concepts & terms
- **Source** — one monitored website or API endpoint; a row in the `sources` table. Has a `scraping_method` (`rss`, `scrapy`, `playwright`, or `api`) that decides which engine handles it.
- **RawDocument** — the raw captured content (snippet or full text) for one URL. The first thing written when a new item is found.
- **Article** — the cleaned, normalized item the rest of the app shows. Starts life with `status = processing`.
- **Celery / Beat** — Celery is the background-job system that runs the workers; "Beat" is its built-in scheduler (the timetable above).
- **RSS / Atom / OPML** — RSS/Atom are standard "here's my latest content" feed formats; OPML is a file format listing many feeds at once (our [publisher_feeds.opml](pharma_ci/config/publisher_feeds.opml)).
- **FreshRSS / Greader API** — FreshRSS is a self-hosted feed reader we run; the Greader (Google Reader) API is how our worker pulls entries from it.
- **Stealth fetch / fingerprint** — pretending, at the network level, to be a real Chrome browser so anti-bot systems let us through.
- **Cloudflare challenge** — the "checking your browser / are you a robot?" interstitial many sites use; Tier 2 of stealth_fetch can solve it.
- **trafilatura / newspaper3k** — open-source libraries that pull the real article text out of a cluttered HTML page (stripping menus, ads, footers).
- **Scrapegraph-ai** — an LLM-powered extractor used as the zero-config fallback to read article links off any layout.
- **Recency / freshness window** — the max age an item may have to be kept (default 24h for listing/Google News; longer for some API sources).
- **url_hash / content_hash** — SHA-256 dedup keys: one over the cleaned URL, one over the first 2,000 chars of text. (A third, *semantic* dedup happens later via vectors — not here.)
- **Keyword GATE** — the include-keyword filter applied at fetch time: an item must mention a tracked drug/disease term to survive. (Deeper LLM relevance is Chapter 3.)

## How it connects to the rest of the platform
- **Upstream (what feeds this):**
  - The **`sources` table**, seeded from the founder's curated bookmarks via [import_bookmarks.py](pharma_ci/scripts/import_bookmarks.py) (company PR/IR pages → listing sources; CT.gov queries → API sources). New indications (e.g. the recent "Breast Cancer HR+/HER2-" onboarding) add rows here.
  - The **Keyword Rules** the user manages in the UI (Chapter on Feeds/Keywords) → compiled into Google News queries.
  - The **publisher OPML catalogue** loaded into FreshRSS.
- **Downstream (what this feeds):**
  - Every survivor goes to **`enrich_article`** → **Chapter 3 (Relevance & Enrichment)**: DeepSeek/LLM relevance scoring, deduplication by meaning, and routing into the right feed(s).
  - From there into the **News feeds / UI**, **alert rules & digests**, and the **Tier-2 intelligence layer** (landscape, catalysts, trial-change detection) — those run on their own Beat schedule and consume the article corpus this engine fills.
- **Shared infrastructure:** Redis (pacing counters + the Google News decoder cache), PostgreSQL/TimescaleDB (the `sources`, `raw_documents`, `articles` hypertables), and the residential proxy pool.

## Current state, gotchas & risks
- **Two ingest layouts live behind flags.** The legacy hardcoded MASH/AUD/ALD beats are the *default*; the registry-driven dispatcher and the converged `fetch_all_feeds` are built but gated OFF (`use_feed_dispatchers`, `INGEST_NM_ENABLED`). Anyone reading the code must check which path is actually live, or they'll misread behavior. The mutual-exclusion is deliberate so a feed is never double-fetched.
- **Google News is the single biggest bot-block risk.** Each Google News link is an opaque wrapper only Google's internal endpoint can decode. We cache decodes in **Redis for 30 days** so a given link is only ever sent to Google once across the whole fleet — a Redis outage degrades this gracefully (decoder falls back to direct calls) but raises block risk. The pacing + jitter exist largely to protect this hop.
- **"Bare-acronym homonym" noise (June 2026).** The keyword matcher skips terms shorter than 4 characters because short acronyms collide with everyday words ("AUD" → "AUDio", "OCA" → "Montes de Oca"). The known feed-starvation incident traced partly to this; see the team's memory note on the feed-ingestion pipeline. `strict_topic_match` was added so a shared big-pharma company name alone can't route an off-topic article into a feed.
- **Date verification is load-bearing and recent (commit `4f39658`).** Listing pages often serve undated links; without the post-fetch page-date check, stale stories slip in. If a publisher buries its date in a format trafilatura can't parse, the article is treated as undatable and **dropped** (`status = filtered_out`) — so an over-aggressive site layout can silently starve a feed.
- **Full-text fetch is best-effort.** Blocked/paywalled pages fall back to the RSS snippet (still usable, but thinner for the LLM). The ≥90-word threshold decides "real article vs JS shell"; sites that load content slowly may fall below it and trigger an extra (slower) browser re-fetch.
- **Scale assumptions.** `dispatch_listing_sources` fans out *all* listing sources every tick — fine at ~50-1,000 launch scale (last one fires ~4-5 min in), but the code comments explicitly say to switch to the batched `dispatch_crawl_batch` near 1,000+. `dispatch_crawl_batch` exists but is **not on the Beat schedule** today.
- **Heavy external dependencies.** Scrapling/StealthyFetcher (a real Chromium), trafilatura, newspaper3k, PyMuPDF, scrapegraphai, googlenewsdecoder, feedparser. Several are imported lazily and degrade to a snippet/skip if missing — so a broken dependency fails quietly rather than loudly.
- **Proxy pool is optional.** If `PROXY_POOL_ENABLED` is off, Tier 3 simply never runs and we're limited to our datacenter IP — fine until a high-value source blocks that IP.

## What to know for the tech meeting
- **"We watch ~1,000 sources every 30 minutes via three paths — FreshRSS publisher feeds (primary), Google News keyword queries (supplementary), and a stealth crawl of company pages that have no feed."** This is the one-sentence summary of the whole engine.
- **"The query *is* the filter."** For Google News we only ask for items matching our keywords, so there's no separate relevance funnel at fetch time — relevance deepening happens later in the LLM stage (Chapter 3). Expect the team to ask "how do you avoid garbage?" — answer: keyword GATE at fetch + LLM relevance after.
- **"Getting blocked is the real engineering problem, and we solve it in layers."** Stealth Chrome fingerprint → human-like pacing → per-domain rate limits → residential proxies → request jitter. Be ready for "what's your anti-bot strategy?"
- **"We never scrape ClinicalTrials.gov / FDA / PubMed / SEC — we use their official APIs."** More reliable and never bot-blocked. Good answer to "isn't scraping fragile/risky?"
- **"Sources self-heal."** Broken sources back off exponentially and re-probe; a DOM-structure change with zero results flags a likely parser break for a human. Likely question: "what happens when a site changes its layout?"
- **Likely question — "Why two scheduling systems?"** Because we're mid-migration from hardcoded per-disease beats to a registry-driven dispatcher that scales to thousands of indications; both are coded, only one is live (flag-controlled).
- **Likely question — "What's your dedup strategy?"** Three tiers: exact-URL hash and content hash here at ingest; semantic (meaning-based) dedup later via vectors in enrichment.
- **Likely question — "How fresh is the data?"** Publisher feeds within ~20 min, the listing monitor within ~30 min, Google News every 2h; everything is then date-verified against the article page and dropped if older than the recency window (default 24h).
- **Known soft spot to acknowledge:** short acronyms and Google News block-risk caused a feed-starvation incident in June 2026; mitigations (4-char minimum, `strict_topic_match`, 30-day decoder cache, jitter) are in place but this is the area to keep watching.

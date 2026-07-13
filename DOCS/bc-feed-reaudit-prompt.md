# Re-audit prompt — Breast Cancer (BC_HRP) feed productionization

Paste the block below as a new task (optionally with `/loop` so it keeps going until clean).
Everything the agent needs to rediscover the system is baked in, so it starts productive.

---

## PROMPT

Re-audit and productionize the **Breast Cancer feed (BC_HRP, scope = HR+/HER2- only)** on the
CI Scientists platform. Find every data-quality error and every out-of-scope / noise item,
fix the root cause in code, backfill the existing data, deploy, and verify to zero. Loop
until every health metric is 0 and the reader-facing feed is clean. Work autonomously; only
stop for destructive actions or genuine scope changes.

### Environment & access
- Postgres: `docker exec -i pharma_ci-postgres-1 psql -U postgres -d pharma_ci` (db `pharma_ci`).
- App containers (each builds its OWN image from `pharma_ci/`): `pharma_ci-api-1`,
  `pharma_ci-celery_worker-1`, `pharma_ci-celery_beat-1`. The worker+beat do ingestion/enrichment.
- Platform UI + API: `http://localhost:8000` (FastAPI serves the SPA; feed API needs a Bearer token).
- Playwright probe (login → click News → Breast Cancer card → screenshot + feed JSON):
  `node tests/_auto/bc_feed_probe.mjs` (admin creds default in the file; same as `tests/_auto/*.mjs`).
- Scope gate module: `pharma_ci/app/feed_scope.py`. Backfills: `pharma_ci/scripts/backfill_*.py`.

### CRITICAL architecture facts (verify, don't assume)
- `INGEST_NM_EXPAND=True` live → the feed reads the **`article_feeds` plane** with `is_content=true`,
  NOT the scalar `Article.feed_key`. Always inventory via:
  `JOIN article_feeds af ON af.article_id=a.id AND af.feed_key='BC_HRP' AND af.is_content`
  and `WHERE a.status NOT IN ('filtered_out','duplicate')`.
- The scope gate is baked into `materiality.content_indications` AND the end of `tag_indications`,
  so every derivation path is scoped. The single source of truth for "is this in HR+/HER2- scope"
  is `feed_scope.bc_hrp_scope_verdict(title, products, molecules, body)`.
- The UI shows `analysis.headline` as the bold title but the gate runs on `article.title` — when a
  slipped item's headline names a disease the gate "should" catch, check the REAL `article.title`.

### Step 1 — Health audit (every count must be 0 except total)
```
WITH feed AS (SELECT a.* FROM articles a
  JOIN article_feeds af ON af.article_id=a.id AND af.feed_key='BC_HRP' AND af.is_content
  WHERE a.status NOT IN ('filtered_out','duplicate'))
SELECT 'total' k,count(*)::text v FROM feed
UNION ALL SELECT 'future/absurd dates',count(*)::text FROM feed WHERE COALESCE(event_date,published_at)>now()+interval '2 days' OR COALESCE(event_date,published_at,scraped_at)>'2100-01-01'
UNION ALL SELECT 'title corruption',count(*)::text FROM feed WHERE title LIKE 'Study Details |%' OR title LIKE '%| ClinicalTrials.gov' OR title LIKE '%- PubMed' OR title ~ 'CDATA'
UNION ALL SELECT 'interstitial/junk',count(*)::text FROM feed WHERE title ~* 'checking your browser|just a moment' OR length(trim(title))<4
UNION ALL SELECT 'exact-dup titles',count(*)::text FROM (SELECT title FROM feed GROUP BY title HAVING count(*)>1) x
ORDER BY 1;
```

### Step 2 — Scope convergence (the REAL noise metric — pattern greps alone lie)
`docker exec pharma_ci-api-1 python scripts/backfill_bc_scope.py` (dry-run) → read the
"currently SURFACED (removed from feed)" number. If >0, the feed carries out-of-scope items.

### Step 3 — Investigate anything non-zero
- Dump titles + enrichment for the offending set (title, event_type, products, molecules, summary),
  classify with `bc_hrp_scope_verdict`, and look at the DROP and the "in-breast-scope" KEEP buckets.
- For NEW leaks: test the verdict on the item's **actual `article.title`** (not the headline). Common
  gaps: a new subtype/modality/other-cancer term; a disease named only in the body; a new title-junk
  shape; a source ingesting an un-scoped firehose.
- Distinguish real bugs from judgment calls (germline testing, competitive read-through where a
  tracked HR+/HER2- drug appears in an adjacent indication — currently KEPT by design).

### Step 4 — Fix the root cause in code
- Scope terms live in `feed_scope.py` regex groups (`_IN_SCOPE`, `_RECEPTOR_IN_SCOPE`, `_SUBTYPE_OUT`,
  `_MODALITY_OUT`, `_BENCH_OUT`, `_BOILERPLATE`, `_OTHER_CANCER`). Precedence in `bc_hrp_scope_verdict`
  matters: other-cancer-title → subtype-title → boilerplate → IN-SCOPE rescue → subtype/modality/bench →
  other-cancer-body. Keep it: in-scope must win over soft-out, but structural "not-an-article"/"wrong-
  primary-subject" hard-outs win over in-scope.
- Title junk: `materiality.is_low_quality_title` / `is_interstitial_title`. Titles clobbered by page
  chrome: the `is_api` guard in `workers/crawl_tasks.fetch_full_text`.
- Dates: `_plausible_pub_date` in `crawler/spiders/listing_spider._parse_date` + `generic_parser._parse_date`;
  PubMed entry-date in `crawler/pubmed._pubmed_entry_date`.
- URL dedup: `crawler/spiders/base_spider.normalize_url`.
- After ANY gate change, add/adjust a case in `tests/test_feed_scope.py` (and `test_url_normalize.py`)
  and run: `docker exec pharma_ci-api-1 python -c "import tests.test_feed_scope as t;[getattr(t,n)() for n in dir(t) if n.startswith('test_')];print('ok')"`
  (no pytest in the container — call the test fns directly). VALIDATE precision by scanning the DROP
  list for any commercial-signal false-drops (approval/deal/phase/readout).

### Step 5 — Deploy (all THREE images, or the worker runs stale code)
```
cd pharma_ci && docker compose build api celery_worker celery_beat
docker compose run --rm --no-deps --entrypoint python api -c "import app.feed_scope, app.materiality, workers.enrich_tasks; print('import ok')"
docker compose up -d --no-deps --force-recreate api celery_worker celery_beat
```
Wait for `curl -s -o /dev/null -w '%{http_code}' http://localhost:8000/` == 200 (takes ~30-60s).

### Step 6 — Backfill to convergence, then re-verify
Hot-copy changed modules into the container OR rely on the rebuild, then run (idempotent) and
RE-RUN each dry-run until it reports 0:
- `scripts/backfill_bc_scope.py --apply` (re-run dry-run until SURFACED = 0)
- `scripts/backfill_titles.py --apply` (CT.gov/PubMed/CDATA; re-run until 0 remain)
- `scripts/backfill_url_duplicates.py --apply`
- `scripts/backfill_pubmed_dates.py --apply` and `scripts/backfill_interstitial_titles.py --apply` if those classes reappear
Then re-run Step 1 + Step 2 (all 0) and the Playwright probe; open the screenshot and eyeball the
top ~20 items + the Upcoming-catalysts panel for anything off-scope.

### Gotchas
- Building only `api` leaves the worker on old code (missing new modules) — build all three.
- The "0-defect" claim is only real if Step 2's SURFACED count is 0 — pattern greps miss the
  soft-out classes (bench/modality/subtype-in-body).
- `enrich_article` re-run on an already-`processed` article raises a duplicate-analysis unique
  violation (pre-existing; rolls back clean) — don't use it as an end-to-end test; instead call
  `tag_indications` + `apply_scope_gates` directly on a real row.
- Match CT.gov/PubMed sources by `url` (ASCII), not `name` (em-dashes get mangled through the pipe).
- Two broad firehose sources dominate ingest volume: `CT — ClinicalTrials.gov (cond=(breast OR mammary) cancer)`
  and `PubMed — ("Breast" OR "Mammary") AND ("Cancer"...)`. Narrowing their queries is a recall/precision
  product decision — filter downstream unless told otherwise.

### Definition of done
Step 1 all 0, Step 2 SURFACED = 0, regression tests pass, code deployed to all 3 images, and the
Playwright screenshot shows a clean HR+/HER2- feed. Report what you found and fixed this run.

---
```
Background: see memory `bc-feed-productionization.md` for the full history of the 2026-07-10/11 work.
```

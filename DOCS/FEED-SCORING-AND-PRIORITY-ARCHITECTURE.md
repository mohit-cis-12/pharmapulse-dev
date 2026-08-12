# Feed scoring & priority architecture — the number, the chip, and everything between them

**Status:** reference · **Written:** 2026-08-12 · **Method:** static source read of this repo only (no VPS, no DB query, no running app)
**Trigger:** a production BC_HRP feed screenshot showing three cards — `[62, Regulatory, Medium]`, `[62, Regulatory, Medium]`, `[95, Regulatory Approval, Alert]` — and the question "what decides those?"

Every claim below is cited as `path:line`. Where the code alone cannot settle a question, it is marked
**UNVERIFIED** and §14 says exactly what to run to settle it. Nothing here was inferred from a live database.

---

## 1. TL;DR

| What you see on the card | What it actually is | Where it comes from |
|---|---|---|
| The number (**62 / 95**) | `article_ai_analysis.materiality` — a 0–100 int | `app/materiality.py:539-560`, written once at enrich time |
| The chip **"Medium" / "High" / "Low"** | `article_ai_analysis.priority` — a band of a *different* 0–100 int | `app/priority.py:179-198` |
| The chip **"Alert"** | **Not a priority value.** A boolean = "an `alerts` row exists for this article" | `app/api/feed.py:163-166` |
| The chip **"Regulatory" / "Regulatory Approval"** | `event_type` prettified — **the same field** that supplies the score's base weight | `src/news/components.tsx:37-49` |
| *"So what:"* italic line | **Not the summary** — `competitive_implications or business_impact` | `app/api/feed.py:181-182` |
| The bullets | `key_facts[:3]`; the summary is only a fallback | `src/news/FeedPage.tsx:486-494` |
| *"Also reported by N other sources"* | `item.duplicates.length`, computed client-side | `src/news/FeedPage.tsx:416, 524` |

Three headline facts:

1. **There are two 0–100 scores on the same row, and the card shows the downstream one while the chip shows the upstream one.** `priority` is an *input* to `materiality`. Not a circularity — a chain.
2. **No LLM produces either number.** One LLM call per article produces the *evidence* (`event_type`, `confidence_score`, `llm_signal`, entities, prose). Every number and every band is deterministic Python plus one DB weights table. The LLM is even *asked* for a `priority_score` — and it is parsed and thrown away (`app/llm.py:607-610` vs `workers/enrich_tasks.py:443`).
3. **"Alert" hides the band.** `PriorityPill` returns early on `isAlert`, so the 95-card's real priority (`high`) is never printed.

---

## 2. The two-engine architecture

```
                      ┌── priority_rule_weights (18 DB rows, re-seeded every deploy)
                      │
ONE LLM call ─────────┤
(collation profile)   │   app/priority.py
event_type            └──► sum(matched rule weights) ──► priority_score (0-100)
confidence_score                                              │
llm_signal                                                    ▼  band_for_score
companies / geography                                  HIGH ≥75 · MED ≥45 · LOW ≥20
regulatory_body                                               │
summary / key_facts                                           ▼  max_priority(kw floor)
                                                     ┌── priority ──┐
                                                     │              │
                                    ┌────────────────┘              └──────────────┐
                                    ▼                                              ▼
                        app/materiality.py                            app/alert_criteria.py
              base(event_type) × factor(priority)                     should_auto_alert()
              + tier_delta + mention_delta                                    │
                                    │                                         ▼
                                    ▼                                 INSERT INTO alerts
                        materiality → THE NUMBER                              │
                                                                              ▼
                                                                 is_alert → the red "Alert" chip
```

Both columns live on `article_ai_analysis` (`app/models/enrichment.py:136-140`), are written in one
`db.add` (`workers/enrich_tasks.py:523`) and one commit (`:579`). **Nothing anywhere reads `materiality`
to compute a priority** — the only two assignments to `ArticleAIAnalysis.priority` in the repo are
`workers/enrich_tasks.py:442` and `scripts/backfill_priority.py:60`.

---

## 3. The full pipeline — raw article to rendered card

| # | Stage | File | Kind |
|---|---|---|---|
| 0 | Discovery / fetch (Google News RSS, FreshRSS, Scrapy, official APIs) | `app/query_builder.py:15,31`; `workers/feed_fetch_tasks.py:288-289` | rules |
| 1 | Keyword rules stamp `Article.keyword_priority` at fetch | `app/models/article.py:120`; `app/query_builder.py:288-300` | rules (user config) |
| 2 | `enrich_article` entry — surfacing feed captured into `feed_key` **before any LLM work** | `workers/enrich_tasks.py:201-209, 229` | rules |
| 3 | Title-quality pre-gate → `filtered_out`, return | `workers/enrich_tasks.py:235-243` | rules |
| 4 | `ensure_english` — 0–2 translate calls, same profile, idempotent | `workers/enrich_tasks.py:251-252`; `app/translation.py:49-85` | **LLM** |
| 5 | **THE enrichment call** — `llm_enrich(title_en, text_en, feed_topic=feed_key, …)` | `workers/enrich_tasks.py:254-257`; `app/llm.py:532-617` | **LLM** |
| 6 | Relevance drop — reads the `relevant` key **of that same call**, 4 carve-outs | `workers/enrich_tasks.py:271-300` | LLM verdict + rules |
| 7 | `tag_indications` + `apply_scope_gates` (BC_HRP HR+/HER2− gate) | `workers/enrich_tasks.py:347-369`; `app/feed_scope.py:374-391` | rules over LLM text |
| 8 | **Priority**: `load_weights` → `score_article` → keyword floor → `max_priority` | `workers/enrich_tasks.py:391-406` | rules (DB weights) |
| 9 | Build `ArticleAIAnalysis` — `priority=` band, `priority_score=` rules int | `workers/enrich_tasks.py:422-453` (`:442-443`) | rules |
| 10 | `is_administrative(title)` **overwrites** the LLM's `event_type` → weight 5 | `workers/enrich_tasks.py:459-460` | rules |
| 11 | Derive `content_type`, `source_tier`, `feed_category`, `event_date`, `subject_match` | `workers/enrich_tasks.py:464-487` | rules |
| 12 | **Materiality** — the badge number | `workers/enrich_tasks.py:515-520` | rules |
| 13 | PROMOTE/DERIVE into `article_feeds` — **can rewrite `article.feed_key` AFTER scoring** | `workers/enrich_tasks.py:553-565` | rules |
| 14 | `_maybe_create_realtime_alert` — the INSERT that becomes the red chip | `workers/enrich_tasks.py:145-198, 578` | rules over LLM+rules output |
| 15 | Commit → `generate_embedding.delay` → semantic dedup → "Also reported by N" | `workers/enrich_tasks.py:588`; `app/dedup.py:36-84` | rules |
| 16 | API read — pure pass-through, no recomputation | `app/api/feed.py:169-210` | — |
| 17 | Card render | `src/news/FeedPage.tsx:448-511` | — |

### 3.1 The LLM's actual contribution

The enrichment prompt is a **hard-coded f-string** at `app/llm.py:557-596`. `ai_model_configs` stores only
provider / model / key / endpoint (`app/schemas/ai_config.py:16, 35-42`) — **there is no prompt column and
no prompt-template table**, so the prompt changes only by deploy. `PROMPT_VERSION = 'v2-keyword-driven'`
is a code constant (`workers/enrich_tasks.py:37`).

- It offers **exactly nine** `event_type` values (`app/llm.py:569-571`). `administrative` and the four Live-capture
  types are **not** offered — they arrive by other routes.
- It **never asks for a priority band.** The three priority-adjacent asks are `priority_score` (0–100),
  `llm_signal` (high|medium|low) and `priority_reasoning` (`app/llm.py:585-587`).
- `priority_score` is parsed (`app/llm.py:607-610`) then **discarded** — `workers/enrich_tasks.py:443` writes the
  *rules* score into that column. The LLM's only surviving influence on the band is `llm_signal == 'high'`
  **and** `confidence_score >= 0.85` → one `+12` rule (`app/priority.py:169-170`).
- Article body is truncated to **8000 chars** (`app/llm.py:57, 595`). Every call has a **60s timeout** (`app/llm.py:65`).
- A missing `relevant` key **defaults to True** — fail-open (`app/llm.py:598-614`).
- On the relevance-**drop** path only, a *second* LLM call fires (`capture_corporate_catalyst` → `classify_json`
  on the **alert** profile, `workers/enrich_tasks.py:307-309`). It does not run on the happy path.
- `app.llm.relevance_gate()` is **dead in the live path** — only `scripts/run_eval.py:68` and the backtest import it.

### 3.2 The heuristic fallback

Triggered by an unusable profile (`app/llm.py:540-541`) or **any** exception during the call — a DeepSeek 402,
a 60s timeout, a JSON parse failure (`app/llm.py:615-617`, a blanket catch). It assigns:

```
event_type = "other"        → EVENT_WEIGHT 35
llm_signal = "low"
confidence_score = 0.3      → trips the -20 low_confidence dampener (app/priority.py:172-174)
priority_score = 0
model = "heuristic-fallback"
relevant = True
```
Defined at `app/llm.py:739-766`. **The only forensic trace is `model_version`.** The enrichment call is *not*
metered into `llm_usage` — `record_llm_usage` is imported in exactly one place, `workers/live_tasks.py:936`.

---

## 4. Engine 1 — `app/priority.py` (produces the chip word)

**Live, not dead.** Exactly two importers repo-wide: `workers/enrich_tasks.py:20` (live) and
`scripts/backfill_priority.py:23` (manual). **No API route imports it**; `app/api/feed.py:23` imports only
`FEED_CATEGORY_VALUES` from `app.materiality`.

`load_weights(db)` does a real SELECT over `priority_rule_weights` on **every article** (`app/priority.py:36-45`).
Table model at `app/models/alert.py:52-65`.

**Bands** (`app/priority.py:22-25, 48-56`): `HIGH ≥ 75 · MEDIUM ≥ 45 · LOW ≥ 20 · else ignore`. Sum clamped 0–100 at `:193`.

### 4.1 The 18 seeded weights (`scripts/seed_weights.py:27-46`)

| rule_key | weight | fires on |
|---|---|---|
| `fda_approval` | **+45** | `event_type == regulatory_approval` — **event type alone, no text check** (`:93-94`) |
| `crl` | +45 | text: "complete response letter" or `\bcrl\b` (`:95`) |
| `warning_letter` | +40 | text: "warning letter" (`:98`) |
| `major_ma_over_1b` | +40 | `event_type == ma_licensing` **and** "billion"/`$Nb` (`:127-129`) |
| `phase3_success` | +35 | phase-3 readout with result words, non-negative (`:106-124`) |
| `phase3_failure` | +35 | same, negative words present |
| `form_483` | +30 | text: "form 483" / "483 observation" (`:99`) |
| `biosimilar_approval` | +30 | text: "biosimilar" + "approv" (`:101`) |
| `patent_litigation` | +22 | text: "patent" + litigation/lawsuit/infringement/court ruling (`:132-135`) |
| `manufacturing_expansion` | +14 | text: CDMO / capacity / facility expansion (`:138-145`) |
| `tracked_competitor` | +12 | `enrichment.companies` non-empty (`:152`) |
| `official_source` | +12 | `regulatory_body` set (`:160-161`) |
| `llm_high_confidence` | +12 | `llm_signal=='high'` **and** `confidence >= 0.85` (`:169-170`) |
| `tracked_therapy_area` | +10 | any non-empty `feed_topic` — **a constant for every ingested article** (`:149-150`) |
| `us_eu_market` | +10 | geography ∩ {US, USA, UNITED STATES, EU, EUROPE, EUROPEAN UNION} (`:155-157`) |
| `low_confidence` | **−20** | `0 < confidence < 0.6` (`:173-174`) |
| `duplicate_low_novelty` | −25 | **INERT — never evaluated** (`:185-190`) |
| `blog_opinion_only` | −15 | **INERT — never evaluated** (`:185-190`) |

**The four ubiquitous signals** (`tracked_therapy_area` 10 + `tracked_competitor` 12 + `us_eu_market` 10 +
`official_source` 12) sum to **44** — one point under the MEDIUM cutoff of 45.

### 4.2 The keyword-priority floor

`keyword_rules.priority` (`app/models/feed_config.py:54-61`, default `medium`, set on the Manage-Keywords
screen) → copied into each generated query descriptor (`app/query_builder.py:288-300`) → stamped onto the
Article at fetch (`workers/feed_fetch_tasks.py:288-289`; FreshRSS path `workers/freshrss_fetch_tasks.py:373, 422`)
→ stored at `app/models/article.py:120` → applied at `workers/enrich_tasks.py:397-406`.

**Two neuterings:**
- A configured `high` is **deliberately downgraded to `medium`** before `max_priority` is called
  (`workers/enrich_tasks.py:404-405`, duplicated in `scripts/backfill_priority.py:54-58`).
- Scrapy-created articles **never set `keyword_priority`** (`crawler/spiders/listing_spider.py:593-607`) — no floor at all.
- The include-keywords supplementary query **hardcodes** `"priority": "medium"` (`app/query_builder.py:315-323`) —
  a floor nobody configured.

`priority_reasoning` — assembled at `workers/enrich_tasks.py:409-414` as
`"<llm sentence> | score N [rules: …]; keyword floor=…"` — is stored on **every** article and answers
"why this band" for any specific row. It is **rendered nowhere** (see §12.19).

---

## 5. Engine 2 — `app/materiality.py` (produces the number)

```python
# app/materiality.py:553-560
base   = EVENT_WEIGHT.get((event_type or "").lower(), _DEFAULT_EVENT_WEIGHT)  # 45
factor = _PRIORITY_FACTOR.get((priority or "").lower(), 0.7)                  # ← the undocumented 0.7
s = base * factor
if source_tier in _TIER_DELTA:  s += _TIER_DELTA[source_tier]
if subject_match is False:      s += _MENTION_ONLY_DELTA
return max(0, min(100, round(s)))
```

### 5.1 `EVENT_WEIGHT` — 29 keys (`app/materiality.py:18-59`)

> Inventory docs that say 27 are wrong.

| Group | event_type | weight |
|---|---|---|
| **Regulatory** | `regulatory_approval` | **95** |
| | `safety_signal` / `safety_alert` | 90 |
| | `regulatory_action` | **88** |
| | `label_change` | 80 |
| **Clinical** | `clinical_readout` | 85 |
| | `trial_results` | 82 |
| | `data_presentation` | 62 |
| **Corporate / deals** | `ma_licensing` | 80 |
| | `partnership` | 66 |
| | `ipo` | 58 |
| | `financing` | 55 |
| **Pipeline / trial lifecycle** | `trial_status_change` | 60 |
| | `trial_initiation` / `trial_start` | 58 |
| | `trial_update` | 55 |
| | `pipeline_update` | 52 |
| **Commercial** | `commercial_launch` | 78 |
| | `pricing` | 64 |
| | `guidance` | 60 |
| **CI Scientists Live** | `earnings_call` | 80 |
| | `medical_congress` | 62 |
| | `investor_conference` | 55 |
| | `kol_webinar` | 45 |
| **Soft** | `personnel` | 40 |
| | `conference` | 38 |
| | `other` | 35 |
| | `commentary` | 30 |
| | `administrative` | **5** |
| *(unknown / unset)* | `_DEFAULT_EVENT_WEIGHT` | **45** (`:60`) |

Only **9 of the 29** are reachable from the enrichment prompt (`app/llm.py:569-571`); `administrative`
arrives via the title override; four via Live ship; **~15 are unreachable in the news path** yet all 29
appear in the Coverage view-criteria event-type picker (`app/api/feed_views.py:20, 187`).

### 5.2 `_PRIORITY_FACTOR` (`app/materiality.py:79`)

`high 1.0 · medium 0.82 · low 0.6 · ignore 0.3` — **plus an undocumented fifth**: any unknown or `None`
priority silently falls to **0.7** via `.get(..., 0.7)` at `:554`.

### 5.3 `_TIER_DELTA` (`app/materiality.py:82`)

`{1: +6, 2: 0, 3: −10}`. A `None`/unknown tier adds **nothing** (`:556` tests membership) — it scores like
tier 2. But `explain()` reports the delta for `source_tier or 2` (`:576`) — a display-only inconsistency.

**Tier is derived from the URL host, not the displayed publisher** (`app/materiality.py:399-410`):

- **Tier 1 (+6)** — `_TIER1_HOSTS` (`:88-92`): clinicaltrials.gov, sec.gov, fda.gov, ema.europa.eu, nih.gov,
  accessdata.fda.gov, nature.com, nejm.org, thelancet.com, jamanetwork.com, sciencedirect.com,
  clinicaltrialsregister.eu. **Plus** any publisher containing `newsroom` / `investor` / `press release`.
- **Tier 3 (−10)** — `_TIER3_HOSTS` (`:94-98`): **news.google.com**, finance.yahoo.com, msn.com, biospace.com,
  marketwatch.com, seekingalpha.com, benzinga.com, stocktitan.net, globenewswire.com, prnewswire.com,
  businesswire.com.
- **Tier 2 (0)** — everything else.

> A corporate PR and its newswire copy of the same story score **16 points apart**.

### 5.4 `_MENTION_ONLY_DELTA` = **−45** (`app/materiality.py:85`)

Applied only when `subject_match is False` (`:558`). **It can never fire on a news card**: `is_subject`
returns `True` unconditionally when `content_type != "trial_update"` (`:139-140`). Its `indications`
argument is accepted and **never read** (`:122-143`) — deliberately, per its docstring.

### 5.5 Where the number is stored and who writes it

`article_ai_analysis.materiality` — nullable indexed **Integer**, one row per article
(`UNIQUE(article_id)`, `app/models/enrichment.py:90-102, 136-138`). Created by
`scripts/add_feed_phase0_columns.py:38-40`.

**Not** on `articles`. **Not** on `article_feeds` — that table has no score column at all
(`app/models/article_feed.py:28-45`), so the same article shows the **identical number on every feed** it is routed to.

Exactly **three** writers:

1. `workers/enrich_tasks.py:515-520` — the live path.
2. `workers/enrich_tasks.py:521-522` — `materiality_override`, the only hand-set score in the system,
   reachable **only** through the Live ship/reship API (`app/api/live_events.py:707-712` → `app/live/ship.py:140`).
3. `scripts/backfill_feed_phase0.py:67-72` — the deploy-time bulk rewrite (see §12.14).
   Plus `scripts/backfill_administrative.py:33-42`, which rescores only `is_administrative` title matches.

`app/retag.py:79-80` and `scripts/reclassify_corpus.py:48-51` import `app.materiality` but touch **only**
`content_indications` — they never rescore.

**`materiality.explain()` (`:563-582`) has ZERO callers.**

---

## 6. The "Alert" chip

### 6.1 Frontend — the deciding lines (`src/news/components.tsx:97-104`)

```tsx
if (isAlert) {
  return (
    <span className="… rounded-full bg-red-600 text-white text-[11px] font-semibold …">
      Alert
    </span>
  );
}
if (!priority || priority === 'ignore') return null;
```

An **early return** with a bare JSX literal. There is no label map. The real band is never printed on an
alerted card. Non-alert pills print the **raw enum** with Tailwind `capitalize` (`:115-117`) — "Medium" is
CSS-cased `medium`. Colour via `priorityTone()` (`src/components/ui/status.ts:53-62`):
`high → negative` (rose outline), `medium → caution` (amber outline), `low`/`ignore` → neutral.

`Priority` has exactly four members — `high / medium / low / ignore` (`app/models/enrichment.py:37-41`).
**There is no `Alert` member of any backend enum anywhere.** The string exists once in the whole repo, at
`src/news/components.tsx:100`.

### 6.2 Backend (`app/api/feed.py:163-166`)

```python
# An article is flagged as an alert when an Alert row exists for it.
_ALERT_EXISTS = (
    select(Alert.id).where(Alert.article_id == Article.id).exists()
)
```

Selected as the 4th column of the page query (`:357`), coerced `bool(al)` (`:374`), copied at `:208`.
**No status predicate, no `alert_type` predicate, no numeric threshold.** `AlertStatus` has five states
(`pending_review / approved / rejected / sent / failed`, `app/models/alert.py:29-34`) — none is checked.

### 6.3 Who writes the Alert row

**The realistic writer for a news card** is `_maybe_create_realtime_alert` (`workers/enrich_tasks.py:145-198`,
called at `:578`), gated by `settings.auto_alert_enabled` (`app/config.py:293-295`, default True) then
`should_auto_alert` (`app/alert_criteria.py:236-273`):

```python
# app/alert_criteria.py:270-273 — DEFAULT gate (no matrix cells checked)
return (priority == Priority.high
        and (analysis.event_type or "").lower() in ALERT_WORTHY_EVENTS)
```

```python
# app/alert_criteria.py:36-39
ALERT_WORTHY_EVENTS = {
    "regulatory_approval", "regulatory_action", "safety_signal",
    "clinical_readout", "ma_licensing", "commercial_launch",
}
```

**In criteria mode the bar drops** to `priority in (high, medium)` (`:267`) — a Medium card *could* then
carry an Alert chip. `tests/test_alert_criteria_consumer.py:6-10, 44-54` asserts the matrix cells are empty
for every seeded feed today, which is why the default HIGH gate is what the screenshot shows.

### 6.4 The alert-**rules** engine is a different thing

`alert_rules` (`app/models/alert_rules.py:35-69`) = `source + conditions(JSONB) + urgency + channels + enabled`.
Its condition vocabulary is **exactly four keys** — `min_materiality`, `terminal_only`, `indications`,
`fields` (`app/api/alert_rules.py:36-37`, validated `:75-99`, matched `app/alert_rules.py:245-281`). It
**cannot** express a priority band, a `priority_score` threshold, a keyword, or an entity.

Its sources are only `("trial_change", "monitor_hit", "catalyst_slip")` (`app/alert_rules.py:48`) —
**there is no news-article source**, so the rule engine never evaluates a BC_HRP news card. Swept hourly at
:25, flushed daily 07:00 UTC (`workers/celery_app.py:376-383`).

It *can* light the chip indirectly: `_fire_immediate` writes `Alert(article_id=candidate["article_id"], …)`
(`app/alert_rules.py:369-377`); `article_id` is carried for `trial_change` (`:137`) and `catalyst_slip`
(`:231`), is `None` for `monitor_hit` (`:195`), and digest-flush alerts pass `None` (`:581, 590`).

Its own hard-coded constants — a **third** parallel grading table: terminal halt 95, tracked-field move 60,
universe entry/exit 40, catalyst slip 70 (`app/alert_rules.py:58-62`). Default firing floor 50; `terminal_only`
rules bypass the floor entirely (`:52, 260-266`). Two seeded SYSTEM rules, both on `trial_change`
(`scripts/create_alert_rule_tables.py:28-41`).

---

## 7. The read path

`_row_to_item` (`app/api/feed.py:169-210`) is the **only** serializer for a feed card, and it is a straight
field copy for both scores — no re-derivation, no transformation. `app/api/feed.py` never imports `app.priority`.

| Wire field | Schema | Source | Rendered? |
|---|---|---|---|
| `materiality: int \| None` | `app/schemas/feed.py:96` | `analysis.materiality` (`feed.py:205`) | **yes** — the number badge |
| `priority: Priority \| None` | `app/schemas/feed.py:74` | `analysis.priority` (`feed.py:190`) | **yes** — the chip word |
| `priority_score: int \| None` | `app/schemas/feed.py:75` | `analysis.priority_score` (`feed.py:191`) | **no** on a news card — only `src/pipeline/views/ArticlesView.tsx:209-211` |
| `is_alert: bool` | `app/schemas/feed.py:99` | `_ALERT_EXISTS` (`feed.py:163-166`) | **yes** — overrides the chip |
| `feed_category: str \| None` | `app/schemas/feed.py:94` | `article.feed_category` (`feed.py:203`) | **never rendered anywhere in `src`** |
| `so_what: str \| None` | `app/schemas/feed.py:97` | `competitive_implications or business_impact` (`feed.py:181-182`) | yes |
| `duplicates: list[RelatedArticle]` | `app/schemas/feed.py:100-101` | `duplicates_for` (`feed.py:213-244`) | yes, as a count |

### 7.1 Ordering — the score plays no part

```sql
ORDER BY coalesce(event_date, published_at) DESC NULLS LAST   -- app/api/feed.py:361, _EVENT_DATE at :43
```

**No secondary tiebreaker.** Rows sharing an event date paginate unstably. Materiality never participates in ordering.

**Divergence:** the *serialized* `event_date` is a 3-way coalesce including `scraped_at` (`:201`) while the
*sort key* is 2-way (`:43`) — an undated card displays a date it does not sort on.

### 7.2 Filtering — the score is only a floor

Base filters always applied: feed membership + `status != filtered_out` + `status != duplicate`
(`app/api/feed.py:305-309`). The duplicate exclusion is what makes the displayed row the cluster representative.

The active saved view's criteria doc adds (`app/api/feed.py:68-97`):
`min_materiality` → `coalesce(materiality,0) >= N` (`:86-87`) · `priority` → **exact enum equality, not a floor**
(`:318-319`) · `content_types` · `event_types` · `source_tiers` · `recency_hours` · `hide_undated` ·
`exclude_mention_only` → `subject_match IS NOT False` (`:88-90`).

**The seeded default view "On-topic monitoring"** (`scripts/seed_feed_views.py:48-57`) sets
`min_materiality: 0` — which `if min_mat:` treats as **falsy**, so it adds no condition. The default BC_HRP
feed therefore applies **exactly one predicate**: `subject_match IS NOT False`. The materiality-45 cutoff
and the high/medium priority filter live only in the non-default **"Leadership brief"** preset
(`scripts/seed_feed_views.py:31-47`). **"Everything"** has `criteria {}` (`:58-63`).

`feed_mutes` is a read-time suppressor by article id, `event_type`, or publisher (`app/api/feed.py:100-124`) —
an `event_type` mute of `regulatory_action` would remove both 62-cards from the feed for everyone.

### 7.3 "Also reported by N other sources"

There is **no count field** — N is `item.duplicates.length` computed client-side
(`src/news/FeedPage.tsx:416, 524`). `duplicates_for` fetches rows where `duplicate_of IN (page ids) AND
status = duplicate`, ordered by `similarity_score DESC` (`app/api/feed.py:223-231`).

**The cluster representative is the earliest-arrived article, not the highest-scoring one.** Primary
selection orders by cosine distance **only** (`app/dedup.py:62-84`), stated in the module docstring at
`:8-10`, and `mark_duplicate` permanently fixes it (`:136-139`) — there is no later re-election by score.
`RelatedArticle` carries no materiality (`app/schemas/feed.py:12-21`), so the UI could not take a cluster
max even if it wanted to.

---

## 8. The render path

`NewsRow` (`src/news/FeedPage.tsx:406-554`). **Pure passthrough** — `newsApi.feed()` (`src/news/api.ts:558-563`)
calls `request()` which ends at `return res.json()` with zero transformation (`:42-43`), and `FeedPage`
renders `data.items` in **server order** with no client-side sort (`:325-334`). The frontend computes
nothing about scoring; it only chooses colours.

```tsx
// src/news/FeedPage.tsx:556-572
function MaterialityBadge({ score }: { score: number | null }) {
  if (score == null) return null;
  const band = score >= 75 ? 'bg-rose-100 text-rose-700'
             : score >= 50 ? 'bg-amber-100 text-amber-700'
             :               'bg-slate-100 text-slate-500';
  …  // tooltip: "Materiality N/100"
}
```

**The badge's colour bands are 75/50 — they do not match the priority bands 75/45/20.** It bypasses the
Tone tokens entirely and has no dark-mode variants.

The category chip is `<CategoryTag>{prettyEvent(item.event_type)}</CategoryTag>` (`:506`) via `EVENT_LABELS`
(`src/news/components.tsx:37-49`): `regulatory_action → "Regulatory"`, `regulatory_approval → "Regulatory
Approval"`. **Same field, two enum values** — not two different fields in one slot. The genuinely different
field, `feed_category`, drives the filter chips (`src/news/categories.ts`) but is **never rendered on a card** —
so the filter taxonomy and the card chip are two different vocabularies.

---

## 9. Reproducing the screenshot

### Card C — `[95, Regulatory Approval, Alert]`

```
EVENT_WEIGHT["regulatory_approval"] = 95      (app/materiality.py:20)
× _PRIORITY_FACTOR["high"]          = 1.0     (app/materiality.py:79)
                                    = 95.0
+ _TIER_DELTA[2]                    = 0       (app/materiality.py:82)
                                    = 95
```

**This is the only solution in the entire parameter space.** Tier 1 → 101 → clamps to 100; tier 3 → 85;
medium → 78. So `priority=high` **and** `source_tier=2` are both forced by the number alone — and the
default auto-alert gate (`high` + `regulatory_approval ∈ ALERT_WORTHY_EVENTS`) independently confirms
`high`. Two paths, same answer.

Its priority.py path: `fda_approval` (45, fires on event type alone) + the four ubiquitous (44) = **89 ≥ 75 → HIGH**.

### Cards A & B — `[62, Regulatory, Medium]`

"Regulatory" is `event_type = regulatory_action` — **not** a literal type `"regulatory"` (which would take
the default 45 and cannot yield 62 at any factor/tier).

```
EVENT_WEIGHT["regulatory_action"]   = 88      (app/materiality.py:21)
× _PRIORITY_FACTOR["medium"]        = 0.82    (app/materiality.py:79)
                                    = 72.16
+ _TIER_DELTA[3]                    = -10     (app/materiality.py:82)
                                    = 62.16  → round → 62
```

**62 is NOT arithmetically unique.** Three other fits exist:
- `data_presentation` / `medical_congress` (62) × high (1.0) at tier 2 → 62
- `regulatory_action` (88) × the **0.7 unknown-priority default** at tier 2 → 61.6 → 62
- `label_change` / `ma_licensing` / `earnings_call` (80) × 0.7 at tier 1 → 62.0

All three are eliminated only by what is **visible**: the chip says "Regulatory" (kills the first) and it
says "Medium" (kills the other two — a null priority makes the pill render **nothing**,
`src/news/components.tsx:104`). **Conditional on the two visible chips, tier 3 is forced.**

### 9.1 The tier-3 finding — worth acting on

Tier 3 does **not** follow from the publishers shown on the cards. Neither `investing.com` nor
`newswire.com` appears in `_TIER1_HOSTS` or `_TIER3_HOSTS` (`app/materiality.py:88-98`), so an
`investing.com` URL derives tier **2** and would score **72, not 62**.

The code-supported explanation is that the stored `article.url` host is still an **unresolved
`news.google.com/rss/articles/…` redirect** — the first entry of `_TIER3_HOSTS` (`:95`). The decoder returns
`None` on any failure (`crawler/fetcher.py:72-118`) and `article.url` is only rewritten when the fetch
produced a result (`workers/crawl_tasks.py:466-469`), while the *displayed* publisher comes independently
from the RSS `<source>` tag via the `source_name or article.publisher` fallback (`app/api/feed.py:177-180`).
That is how a card reads "Posted on Investing.com" while scoring off a Google host.

**NOT FOUND:** any code that assigns a tier from the display-publisher string.

> **Practical consequence:** of the 33-point gap between the 62-cards and the 95-card on what is plainly the
> same story, roughly **10 points are a URL-resolution artifact, not editorial judgement.** Compounded by
> §7.3 — the first-seen aggregator copy owns the cluster and its −10 forever.

### 9.2 Could the number be the priority.py sum instead?

No. 95 and 62 are **not reachable** as `priority.py` sums given the plausible-firing weights.
`fda_approval` (45) and `major_ma_over_1b` (40) are mutually exclusive — both key off the same `event`
variable (`app/priority.py:93` vs `:127`) — so 95 has no subset that reaches it. And structurally,
`priority_score` is never rendered on a news card at all (§7).

---

## 10. The other numeric scales in this codebase — do not confuse them

There are **five** independent 0–100-ish scales. Only the first is the feed badge.

| # | Scale | Function | Stored | Shares `EVENT_WEIGHT`? |
|---|---|---|---|---|
| 1 | **Article materiality** | `app/materiality.py:539` | `article_ai_analysis.materiality` | — (it *is* the table) |
| 2 | **Priority rule sum** | `app/priority.py:179` | `article_ai_analysis.priority_score` | no — its own 18 DB rows |
| 3 | **Trial-change materiality** | `app/trial_diff.py:181-247` | `trial_changes.materiality` (`app/models/trial_change.py:72`) | **no** — a per-**field** base table `_FIELD_BASE` (`:18-29`) with hardcoded overrides (TERMINATED 95, phase 80, eligibility 42), **no** priority factor, **no** tier delta, **no** subject_match, **no** scope gate |
| 4 | **Foresight impact** | `app/foresight.py:142-145, 180-182` | `Signal.score = impact × 10` (`:233-236`) | no — own 0–1 catalyst-type table |
| 5 | **Catalyst impact magnitude** | `app/catalyst_impact.py:47-60, 189-206` | own | no — `base × phase_mult × confidence_mult`, "follows the materiality pattern" but shares no table |

`app/materiality.py:9-10` claims trial changes are graded on "the same scale" — **the scale is shared, the
weight table is not.** The trial-change score surfaces as an **inline sidecar** on trial-update cards
(`app/schemas/feed.py:24-46`; `app/api/feed.py:247-267, 370-376`), never merged into the article badge,
fetched by NCT with `materiality >= 50` (`app/trial_change_feed.py:34, 93-109`) and **no indication or
scope filter** — so the inline diff on a BC_HRP card is not scope-gated.

`app/events.py` is the **CuratedEvent timeline builder**, not a scorer — it *consumes*
`TrialChange.materiality >= 40` (`:76-87`). `app/catalyst_extract.py` consumes the priority **band** as a
selection filter only (`:142-149`).

### 10.1 CI Scientists Live captures use the same function

`ship_event` creates an `event_capture` Article at `source_tier 1` (`app/live/ship.py:107-114`) and enqueues
`enrich_article(manual_ship=True)` (`:144-147`), which forces `subject_match = True`
(`workers/enrich_tasks.py:494-511`) and scores via the `earnings_call 80` / `medical_congress 62` rows.
Live ship attaches feeds with `routing_basis='manual'` (`app/live/ship.py:119-122`), bypassing the content
scan and therefore the BC_HRP scope gate for membership.

### 10.2 Feed scope is a membership gate, never a score term

`apply_scope_gates` is a pure, DB-free filter over a list of **feed keys** — it returns a filtered key list,
never a number (`app/feed_scope.py:374-391`). Only BC_HRP has a gate registered (`:368-371`).
`bc_hrp_scope_verdict` returns `(is_out_of_scope, reason)` (`:262-365`) — a boolean plus a label.

The scope-gated list flows to `promote_article_feeds` → `article_feeds.is_content`
(`workers/enrich_tasks.py:533-541`). **That is the only place it has effect.** The materiality write takes
exactly four inputs; no scope, no feed key, no date, no DB weight (`workers/enrich_tasks.py:515-520`).

Two caveats worth knowing:
- Feed visibility filters on `article_feeds.is_content` **only when `ingest_nm_expand` is ON**; otherwise it
  falls back to the scalar `Article.feed_key`, which the scope gate does not clear
  (`app/membership.py:95-113`). Code default is **False** (`app/config.py:303-310`) — **UNVERIFIED in prod**.
- The scalar `Article.feed_key` is only reassigned when the scope-gated content set is **non-empty**
  (`workers/enrich_tasks.py:553-565`) — so an article whose only content feed was scope-dropped keeps
  `feed_key='BC_HRP'`.
- `subject_match` is computed from `article.title` (**original language**) while `tag_indications` and the
  scope gate used `title_en` (`workers/enrich_tasks.py:347-348` vs `485-487`). That asymmetry — not the
  score — is why `app/translation.py:5` names materiality in its docstring.

---

## 11. The tuning surface

### 11.1 Code constants — a deploy to change

| Knob | Location |
|---|---|
| `EVENT_WEIGHT`, `_PRIORITY_FACTOR`, `_TIER_DELTA`, `_MENTION_ONLY_DELTA` | `app/materiality.py:18-85` |
| `_TIER1_HOSTS` / `_TIER3_HOSTS` — the entire source-trust model | `app/materiality.py:88-98` |
| Priority band cutoffs 75 / 45 / 20 | `app/priority.py:22-25` |
| `ALERT_WORTHY_EVENTS` | `app/alert_criteria.py:36-39` |
| The enrichment prompt + `PROMPT_VERSION` | `app/llm.py:557-596`; `workers/enrich_tasks.py:37` |
| `MaterialityBadge` colour bands 75 / 50 | `src/news/FeedPage.tsx:559-563` |
| Agent-nomination floors AUTO 75 / REVIEW 50 | `app/agent_nominate.py:73-81` |
| Trial-change surfacing floor `DEFAULT_MIN_MATERIALITY = 50` | `app/trial_change_feed.py:34` |

**There is no DB table, column, or settings field that tunes any materiality constant.** The only weight
table in the system is `priority_rule_weights`, which feeds `priority.py`, not `materiality.py`.

### 11.2 DB rows

| Knob | Table / file | Reality |
|---|---|---|
| 18 rule weights + `is_active` | `priority_rule_weights` (`app/priority.py:36-45`) | **No API route, no frontend surface anywhere in the repo.** Direct SQL or edit the seed script — and `seed_weights.py` runs on every deploy with `ON CONFLICT DO UPDATE` (`:57-60`), so a hand-tuned weight **silently reverts** |
| Keyword-priority floor | `keyword_rules.priority` (`app/models/feed_config.py:54-61`) | Manage-Keywords screen. `high` is demoted to `medium` before use |
| Indication vocabulary | `therapy_areas.keyword_terms` (`app/indications.py:227-239`) | Reaches `is_subject` → the −45. **Only bites `trial_update` rows** — cannot move a news card |
| Saved-view criteria | `feed_views.criteria` (`app/api/feed_views.py:52-62`) | All **cutoffs on the stored score**, never re-weightings |
| Alert-rule conditions | `alert_rules.conditions` (`app/api/alert_rules.py:37, 87-89`) | `min_materiality` validated 0–100 — again a threshold |
| Read-time mutes | `feed_mutes` (`app/api/feed.py:100-124`) | Suppress by id / event_type / publisher |
| `sources.trust_score` | 1–10, editable | **No scorer reads it.** Only consumer is an `ORDER BY` (`app/api/sources.py:224`) |
| AI provider/model | `ai_model_configs` | Re-read per call (`app/llm.py:193-225`) — an AI-Settings change takes effect on the very next article, no restart. **No prompt column** |

### 11.3 Flags

- `app/feature_flags.py:20-92` — 12 DB-overridable runtime flags on a 15s TTL. **None changes scoring.**
- `auto_alert_enabled` (`app/config.py:293-295`, default True) — the master switch for the red chip.
  Env-only, `@lru_cache`'d, **not** in the flag registry: restart required.
- `ingest_nm_expand` (`app/config.py:303-310`, default False) — whether feed visibility reads
  `article_feeds.is_content` or the scalar `feed_key`, i.e. whether the BC_HRP scope gate can hide anything.
- `config_template_enabled` (`app/config.py:370`, default False) — the one flag that switches scoring
  *inputs*: it resolves the alert-criteria matrix from a class template (`app/alert_criteria.py:53-67`) and
  the `keyword_rules` — **including each rule's `priority` floor** — from the template rather than the
  feed's own rows (`app/query_builder.py:255-285`).
- `strings_route_content` (`app/materiality.py:249-259`) — whether analyst keyword strings also route
  scraped content.

---

## 12. Sharp edges

### Scoring

1. **Unknown event types score 45; unknown priority silently multiplies by 0.7** (`app/materiality.py:553-554`).
   A model returning an event type outside the nine offered lands mid-table rather than being flagged.
2. **The LLM's priority multiplies a rules table.** `priority` is an *input* to `materiality`, so
   *"priority == high AND materiality >= 85"* is **one signal wearing two hats**, not two agreeing signals.
   Documented in `DOCS/mcp-server-plan/autoalert/A2-FILTER-DESIGN.md:200-235`; §2.1 (`:239-268`) publishes
   the reachable-value lattice, which contains `regulatory_action/medium/tier-3 = 62` and
   `regulatory_approval/high/tier-2 = 95` exactly.
3. **`fda_approval` contributes 45 of the 75 HIGH points on `event_type` alone, with no text corroboration**
   (`app/priority.py:93-94`). Measured consequence: **265 of 268 HIGH BC_HRP cards in 30 days were
   `regulatory_approval`** (`DOCS/BC-FEED-MISSING-NEWS-ROOT-CAUSE.md:210-246`; `app/agent_nominate.py:29-35`).
4. **`regulatory_action` has no rule branch at all** (`app/priority.py:92-176`), topping out at the ubiquitous
   44 against a 45 cutoff — one point. Any Medium on a "Regulatory" card is decided by a text-scan rule,
   `llm_high_confidence`, or the keyword floor, and you cannot tell which without reading `priority_reasoning`.
5. **A user-set keyword `high` is deliberately demoted to `medium`** (`workers/enrich_tasks.py:404-405`).
   1,787 BC_HRP articles carry a `keyword_priority='high'` that can never on its own produce a High card.
   Scrapy articles get no floor at all; the include-keywords lane hardcodes one nobody configured.
6. **A provider failure degrades silently** — see §3.2. Only trace is `model_version`; not metered into `llm_usage`.
7. **Two of the 18 seeded rules are inert** — `duplicate_low_novelty` (−25) and `blog_opinion_only` (−15)
   are never evaluated (`app/priority.py:185-190`).

### Ordering and identity

8. **The dedup cluster representative is the earliest-arrived article, not the highest-scoring one** (§7.3).
   Combined with the −10 aggregator delta, **a story first picked up from a newswire owns its −10 forever**,
   even after the tier-1 primary is folded into its cluster. Very likely why the screenshot shows the same
   story three times at two different scores.
9. **The feed sorts by date only, with no tiebreaker** (`app/api/feed.py:361`). Rows sharing a date paginate
   unstably. And the *displayed* date is a 3-way coalesce while the sort key is 2-way — an undated card
   shows a date it does not sort on.
10. **The client requests `limit: 100` and never sends an offset** (`src/news/FeedPage.tsx:78-90`) though the
    API allows 200 + offset (`app/api/feed.py:441-442`). See `DOCS/BC-FEED-MISSING-NEWS-ROOT-CAUSE.md`.

### The Alert chip

11. **`is_alert` is monotonic and unfiltered.** Rejection is a status flip only (`app/api/review.py:518-533`)
    and **no code path deletes an Alert row** — a rejected alert paints the card red forever. The read-side
    EXISTS filters neither status nor `alert_type`, while the write-side idempotency guard *does* filter
    `alert_type == real_time` (`workers/enrich_tasks.py:161-166`). So the **daily digest** Alert, anchored to
    `rows[0][0].id` — an arbitrary article (`workers/enrich_tasks.py:859-860`) — and workflow digests anchored
    to "the most recent article in the corpus" (`app/workflows_runtime.py:231-253`) **permanently light
    innocent cards**.
12. **The alert gate reads a possibly-rewritten feed key.** `should_auto_alert` calls
    `load_criteria(db, article.feed_key)` (`app/alert_criteria.py:248`) at `workers/enrich_tasks.py:578` —
    *after* PROMOTE/DERIVE reassigns `article.feed_key` at `:564-565`, and after the score was computed from
    the key captured at `:229`. The chip can be decided against a different feed's matrix than the one that
    scored the article.
13. **Rendering is inconsistent across pages.** The article-detail header hardcodes `isAlert={false}`
    (`src/news/ArticlePage.tsx:387`), so a story showing red "Alert" in the feed shows "High" on its own page;
    the sidebar row (`:258`) passes the real flag. The home preview and detail sidebar render **no**
    `MaterialityBadge` at all (`src/news/HomePage.tsx:124-129`) — the same story shows a score in one place
    and not another.
14. **`ALERT_SCORE_THRESHOLD = 50` (`workers/enrich_tasks.py:38-39`) is dead code** — one occurrence
    repo-wide, its own definition. **Do not quote it as a threshold.** Two banding helpers in the same file
    are dead too (`:50-55`, `:878-886`).

### Write-path hazards

15. **The init-chain backfill rewrites the corpus on every deploy.** `scripts/backfill_feed_phase0.py` is
    wired at `docker-compose.yml:96` and rewrites `an.materiality` for **every article with a non-null
    `feed_key`**, its only filter (`:43-74`). For a normal news card it re-asserts the *identical* number
    (same function, same stored band). What it genuinely destroys:
    - `content_type` back to URL-derived (`:57`), clobbering a Live capture's `event_capture` that
      enrichment explicitly preserves (`workers/enrich_tasks.py:464-465`);
    - `source_tier` re-derived (`:59`) — `publisher="CI Scientists Live"` matches no tier-1 marker, so a
      shipped capture's tier 1 becomes 2 and loses +6;
    - `event_date = published_at or scraped_at` (`:60`), overwriting both the ship-set `starts_at`
      (`app/live/ship.py:110`) and enrichment's deliberate NULL for undated news
      (`workers/enrich_tasks.py:480-484`) — which **lifts undated items in the date-ordered feed**;
    - **`materiality_override`** — the only hand-set score in the system — **survives exactly until the next deploy.**
16. **`scripts/backfill_priority.py` rewrites `priority` and `priority_score` but never `materiality`**
    (`:53-63`). Re-tune the weights, run it, and every materiality score is left computed from the
    superseded band. Only `backfill_feed_phase0.py` re-couples them, and only on a deploy. It also re-scores
    with `feed_topic=art.feed_key` — the **post-rewrite** key, not the original surfacing one.
17. **Re-enrichment cannot overwrite.** `enrich_article` always constructs a fresh `ArticleAIAnalysis` and
    `db.add`s it (`workers/enrich_tasks.py:422, 523`); there is **no delete, merge, or ON CONFLICT anywhere**.
    `article_ai_analysis.article_id` is UNIQUE, so re-running on an analysed article raises IntegrityError →
    blanket except → `self.retry` → **3 wasted LLM calls** → permanent failure. The module's own docstring
    records this as a live staging failure (`:636-640`), contradicting a neighbouring "idempotent" comment
    at `:627` (idempotence holds only for articles with **no** analysis row yet — which is exactly what the
    sweep and backfills target).
18. **One analysis per article, never per feed.** The prompt and the priority scorer see only the single
    surfacing `feed_key`, and the score is identical on every feed the article is routed to.
    `analysis.feed_prior` preserves the original (`workers/enrich_tasks.py:435`).
19. **Celery caps enrichment at 120s soft / 150s hard** (`workers/celery_app.py:133`) against a 60s per-call
    LLM timeout — a translate + enrich article can die before the analysis row is written.

### Observability and test coverage

20. **There is no explanation surface for either number.** `materiality.explain()` has **zero callers**.
    `priority_reasoning` is stored and serialized (`app/schemas/article.py:57`) but rendered **nowhere** in
    `src` — only a type declaration at `src/news/api.ts:291`. `GET /articles/{id}/audit`, documented as the
    only endpoint explaining why an article was kept or dropped, returns `priority`, `priority_score`,
    `priority_llm_signal`, `event_type`, `confidence_score`, `model_version`, `prompt_version` — but
    **not `materiality` and not `priority_reasoning`** (`app/api/articles.py:238-250`).
    `ArticleAIAnalysisRead` omits `materiality` and `subject_match` (`app/schemas/article.py:28-62`), which
    is the backend reason the detail page shows no badge.
21. **Zero unit tests on either scorer.** No test under `pharma_ci/tests/` imports `app.priority`; none calls
    `materiality.score`, `explain`, or references `EVENT_WEIGHT`. The only materiality functions with
    coverage are `derive_feed_category`, `content_indications`, `is_subject`, `tag_indications`
    (`tests/test_indications.py:142, 175`). The real gate on these numbers is `tests/test_agent_nominate.py` —
    12 gates over materiality 95/85/60/10 and tier 1/3 (`:70-190`), in the CI suite at
    `tests/run_ci_suite.py:40` — but it pins the **consumers'** thresholds, never the score itself.

---

## 13. Design intent vs. shipped

`Plan.txt:189-224` is the spec `app/priority.py` cites in its own docstring. **The bands match exactly;
nothing else does.**

- The spec's formula opens with a `source_weight` term and includes `novelty_score` — **neither implemented.**
  The shipped substitute is the hard-coded host allowlist; `sources.trust_score` sits unread.
- The weights were to live in a hot-reloadable `priority_rules.yaml` — *"tune without redeploying"*
  (`Plan.txt:224`) — and shipped as a postgres table **with no UI that a deploy overwrites.**
- Every weight was retuned from spec: `fda_approval` 30→45, `tracked_competitor` 20→12,
  `tracked_therapy_area` 20→10, …
- The planned `GET /articles/{id}/alert-worthiness` endpoint that `DOCS/mcp-server-plan` repeatedly
  references as wrapping `priority.score_article` **does not exist** — it is planned only.

The project's own retraction is worth ending on: over 45 days the nomination tiers produced
**0 AUTO / 341 REVIEW** against a human baseline of 10.6/month, and tiered the day's highest-materiality
story (`m=95 p=77`) as `log` (`DOCS/mcp-server-plan/11-CORRECTIONS-AND-OPEN-QUESTIONS.md:118-148`).

> **These scores were built to rank a list for a human who is about to read it — not to gate one.**

---

## 14. Open questions & how to settle them

Everything below is **UNVERIFIED from the repo alone**. Each needs one read-only query on production.

| # | Question | How to settle it |
|---|---|---|
| 1 | Are the 62-cards really tier 3 via an unresolved `news.google.com` URL? | `SELECT url, publisher, source_tier FROM articles WHERE id IN (…);` — if `url LIKE 'https://news.google.com/rss/articles/%'`, §9.1 is confirmed |
| 2 | How widespread is #1? | `SELECT source_tier, count(*) FROM articles WHERE url LIKE '%news.google.com/rss%' GROUP BY 1;` |
| 3 | Which of the three routes gave cards A/B their Medium band? | `SELECT priority_reasoning FROM article_ai_analysis WHERE article_id = …;` — the string is already stored |
| 4 | Production value of `ingest_nm_expand` (does the BC_HRP scope gate hide anything?) | read the env on the box |
| 5 | Are any feed alert-matrix cells checked (would drop the Alert bar to `medium`)? | `SELECT count(*) FROM feed_alert_criteria WHERE checked;` |
| 6 | How many cards are red because of a **rejected** or **digest** alert? | `SELECT a.status, a.alert_type, count(*) FROM alerts a GROUP BY 1,2;` |
| 7 | Is the include-keywords lane live for BC_HRP? | `scripts/seed_include_keywords.py:33-63` seeds only MASH/AUD/ALD; BC_HRP's list is set through `app/api/filter_config.py:81` |
| 8 | How many BC_HRP rows are on `heuristic-fallback`? | `SELECT count(*) FROM article_ai_analysis WHERE model_version = 'heuristic-fallback';` |

**Correction to an earlier draft of this analysis:** `priority_score` **is** on the wire — present at
`app/schemas/feed.py:75` and populated at `app/api/feed.py:191`. It is simply never rendered on a news card.
The conclusion (the badge binds `item.materiality`) is unaffected.

---

## 15. Appendix A — card anatomy, field by field

```
┌──────────────────────────────────────────────────────────────────────────┐
│ [ 95 ]  Qilu's Afuresertib NDA accepted for HR+/HER2- breast cancer      │
│   ▲     ▲                                                                │
│   │     └─ analysis.headline ?? article.title      FeedPage.tsx:451-453  │
│   └─ analysis.materiality, banded ≥75 rose / ≥50 amber   :450, 556-572   │
│                                                                          │
│ So what: This NDA acceptance introduces a potential first domestic …     │
│   └─ competitive_implications ?? business_impact     app/api/feed.py:182 │
│                                                                          │
│ • NDA accepted by CDE on August 11, 2026                                 │
│ • Drug is an oral pan-AKT inhibitor targeting PI3K/AKT pathway           │
│ • Indication: HR+/HER2- locally advanced or metastatic …                 │
│   └─ analysis.key_facts[:3]  (summary is the fallback)  :486-494         │
│                                                                          │
│ 12 Aug  •  [Regulatory Approval]  [Alert]   Posted on Qilu News…        │
│   ▲            ▲                    ▲            ▲                       │
│   │            │                    │            └─ source.name ?? article.publisher  :177-180
│   │            │                    └─ is_alert → EXISTS(alerts)  :163-166
│   │            └─ prettyEvent(event_type)   components.tsx:37-49         │
│   └─ coalesce(event_date, published_at, scraped_at)  :201                │
│                                                                          │
│ ⌄ Also reported by 3 other sources                                       │
│   └─ item.duplicates.length, client-side       FeedPage.tsx:416, 524     │
└──────────────────────────────────────────────────────────────────────────┘
```

## 16. Appendix B — file index

| Concern | File |
|---|---|
| The number | `pharma_ci/app/materiality.py` |
| The band | `pharma_ci/app/priority.py` · `pharma_ci/scripts/seed_weights.py` |
| The one LLM call + prompt | `pharma_ci/app/llm.py:532-617` |
| Orchestration (all 18 stages) | `pharma_ci/workers/enrich_tasks.py` |
| The Alert gate | `pharma_ci/app/alert_criteria.py` |
| The alert-rule engine (separate) | `pharma_ci/app/alert_rules.py` · `pharma_ci/app/models/alert_rules.py` |
| Read path + `is_alert` | `pharma_ci/app/api/feed.py` · `pharma_ci/app/schemas/feed.py` |
| Saved views / criteria | `pharma_ci/app/api/feed_views.py` · `pharma_ci/scripts/seed_feed_views.py` |
| Columns | `pharma_ci/app/models/enrichment.py:136-140` |
| Dedup / cluster representative | `pharma_ci/app/dedup.py` |
| Scope gate (membership only) | `pharma_ci/app/feed_scope.py` |
| Trial-change scale (different) | `pharma_ci/app/trial_diff.py` · `pharma_ci/app/trial_change_feed.py` |
| Render | `src/news/FeedPage.tsx` · `src/news/components.tsx` · `src/components/ui/status.ts` |
| Deploy-time rewrites | `pharma_ci/scripts/backfill_feed_phase0.py` · `pharma_ci/docker-compose.yml:82, 96` |

### Related reading in this repo

- `DOCS/BC-FEED-MISSING-NEWS-ROOT-CAUSE.md` — the retrieval side: 1,206 of 4,250 rows visible, the 100-row cap
- `DOCS/mcp-server-plan/autoalert/A2-FILTER-DESIGN.md` — the reachable-value lattice for these two scores
- `DOCS/mcp-server-plan/11-CORRECTIONS-AND-OPEN-QUESTIONS.md:118-148` — the 0-AUTO/341-REVIEW measurement
- `Plan.txt:189-224` — the original priority spec

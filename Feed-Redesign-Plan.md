# Feed Redesign — Build Plan
**Coverage & Materiality Console + Trial Change Intelligence**
_Status: design on paper. No code yet. All work targets STAGING (:8001); production (:8000) untouched; every phase Playwright-tested green._

---

## 0. Why
The MASH / AUD / ALD "news" feeds are dominated by off-topic ClinicalTrials.gov
records (AUD 100%, ALD 100%, MASH ~90%), the list sorts by **fetch time** but
shows **publish time** (the "backdated" symptom), trial items are dated by their
**record-edit date**, and raw `{{…}}` template titles leak in. We are rebuilding
the feed around two systems a senior CI function actually needs:

1. **Coverage & Materiality Console** — the analyst's coverage model + materiality
   discipline, made executable as a tick UI applied at *read time*. No hardcoded
   relevance rules.
2. **Trial Change Intelligence** — turn a CT.gov version change into an
   interpreted, graded, "so-what" competitive move (status / enrollment / sites /
   dates / endpoints), not a static `[STATUS] Title`.

### Principles (govern everything below)
- **Grounded or silent** — every item carries provenance (primary source, event
  date, verify-link).
- **Materiality over volume** — the system grades and ranks; loud things loud.
- **Non-destructive & auditable** — items are *muted*, never silently dropped;
  there is always a recoverable, logged "muted shelf."
- **Event-date integrity** — date by when the development happened, never by crawl
  or record-edit time.
- **So-what, not just what** — surface the competitive implication.

---

## 1. What already exists we can leverage (de-risks the build)
| Capability | Where | Note |
|---|---|---|
| Rich per-article enrichment | [enrichment.py `ArticleAIAnalysis`](pharma_ci/app/models/enrichment.py#L89) | Already has `event_type, priority, priority_score, companies, products, molecules, indications, geography, regulatory_body, trial_ids, trial_phase, competitive_implications, affected_assets, business_impact, recommended_action, confidence_score`. The feed read path **ignores all of it today.** |
| Tick-grid UI pattern | [AlertCriteriaPage.tsx](src/news/AlertCriteriaPage.tsx) + [feed_config.py](pharma_ci/app/models/feed_config.py) | `AlertTopic` / `FeedAlertCriterion` / `FeedCompetitionGroup` / `FeedAlertFilter` — copy this exact pattern for the feed display console. |
| Per-feed filter store | [feed_filter.py `FeedFilterConfig`](pharma_ci/app/models/feed_filter.py) | `recency_hours`, include/exclude keywords, blocked publishers, `ai_relevance_enabled`. |
| Trial spine + status history | [intelligence.py `LandscapeTrial` / `TrialStatusHistory`](pharma_ci/app/models/intelligence.py#L38) | Holds latest enrollment, locations_count, dates, phase, status; status-only timeline exists. |
| Change feed primitive | [intelligence.py `Signal`](pharma_ci/app/models/intelligence.py#L153) | `signal_type` already includes `trial_status_change`; has `title, why, score, meta`. |
| CT.gov ingestion | [crawler/clinicaltrials.py](pharma_ci/crawler/clinicaltrials.py), [listing_spider.py](pharma_ci/crawler/spiders/listing_spider.py#L419) | The place the relevance gate is skipped (L419-421). |
| Feed read path | [api/feed.py `_feed_rows`](pharma_ci/app/api/feed.py#L122) | Single chokepoint to apply views/mutes + reorder. |

---

## 2. Data model (new tables + columns)

### 2.1 System 1 — Coverage & Materiality
**New columns on existing tables** (set during enrichment):
- `articles.event_date` (DateTime, tz) — the *true* development date. For news =
  published_at; for trials = the date the **material change** happened (from the
  diff), not lastUpdatePostDate. **This becomes the sort + display key.**
- `articles.content_type` (String) — `news | trial_update | filing | conference`.
- `articles.source_tier` (SmallInt) — 1 primary (company PR, SEC, FDA, CT.gov,
  journal) · 2 trade press · 3 aggregator/syndication.
- `article_ai_analysis.subject_match` (Bool) — true when the asset/indication is
  the article's *subject*, false when only a passing/exclusion-criteria mention.
- `article_ai_analysis.materiality` (SmallInt 0-100) — graded score (see §3.3).

**New tables:**
```
feed_view                       -- a saved lens over a feed
  id, feed_key, name,
  scope            ENUM(team, personal)
  owner_user_id    uuid NULL    -- null for team baseline
  is_default       bool
  criteria         JSONB        -- the tick selections (see shape below)
  position         int, created_at, updated_at

feed_mute                       -- the auditable "muted shelf"
  id, feed_key, owner_user_id NULL (team/personal),
  target_kind      ENUM(article, rule, source, entity)
  target_value     text         -- article_id / domain / company / event_type
  reason           text
  created_by       uuid, created_at
  -- un-mute = delete row; everything logged via app.audit.record
```
`feed_view.criteria` JSONB shape (mirrors the FeedAlertFilter "doc" approach so
there's no rigid schema and "no hardcoded rules"):
```jsonc
{
  "content_types":  ["news","trial_update","filing"],     // [] = all
  "trial_status":   ["RECRUITING","ACTIVE_NOT_RECRUITING","TERMINATED"],
  "phase":          ["2","3"],
  "event_types":    ["regulatory_approval","clinical_readout","ma_licensing"],
  "source_tiers":   [1,2],
  "priority":       ["high","medium"],
  "relevance": { "require_subject_match": true,
                 "exclude_mention_only": true,
                 "scope": "my_assets" },          // my_assets | indication | all
  "recency_hours":  168,
  "hide_undated":   true,
  "min_materiality": 40
}
```

### 2.2 System 2 — Trial Change Intelligence
```
trial_version                   -- raw versioned snapshot (one per CT.gov version)
  id, nct_id, version_no, version_date,
  snapshot   JSONB              -- normalized fields we diff (status, enrollment,
                                --   dates, sites[], arms[], endpoints[], sponsor…)
  content_hash, fetched_at
  UNIQUE(nct_id, version_no)

trial_change                    -- one detected, graded, interpreted change
  id, nct_id, indication, asset, sponsor,
  field        text             -- status | enrollment | primary_completion |
                                --   sites | phase | endpoints | eligibility | sponsor
  old_value    text, new_value text,
  magnitude    text             -- "-50%", "+2 sites", "slipped 6 mo"
  direction    ENUM(up,down,slip,accel,add,remove,flip,none)
  materiality  SmallInt 0-100,
  so_what      text             -- the competitive implication (LLM, grounded)
  version_from_date, version_to_date,
  article_id   uuid NULL,       -- the feed item this change rendered as
  signal_id    uuid NULL,       -- rolled into Signal when material
  detected_at
```
Roll-ups (asset / competitor / trajectory) are **queries** over `trial_change`,
not new tables.

---

## 3. Pipeline changes

### 3.1 Ingestion (fixes the pollution + dating at the source)
- **CT.gov relevance** ([crawler/clinicaltrials.py](pharma_ci/crawler/clinicaltrials.py)):
  map indication bookmarks to `query.cond` / intervention bookmarks to `query.intr`
  (not full-text `query.term`); set `content_type=trial_update`, `source_tier=1`.
- **Re-enable a relevance gate** for CT.gov in
  [listing_spider.py L419-421](pharma_ci/crawler/spiders/listing_spider.py#L419):
  the gate is now *view-driven*, but ingestion still drops exclusion-criteria-only
  matches (kills the AUD oncology trials) and tags `subject_match`.
- **Title hygiene**: reject/strip `{{…}}`/template + stray markup; fix the
  mislabeled "Akero Therapeutics — Events" source that points at novonordisk.com.
- **Event-date integrity**: never write lastUpdatePostDate into `event_date`.

### 3.2 Enrichment
Set the new columns: `content_type`, `source_tier`, `subject_match`,
`materiality`, and `event_date` (= published_at for news). Most inputs already
exist on `ArticleAIAnalysis`.

### 3.3 Materiality scoring (shared by both systems)
A small, transparent scorer (rules first, LLM nudge second) → 0-100 from:
event_type weight × source_tier × priority × subject_match × recency. Same scale
grades `trial_change.materiality`. Rules live in code but the **thresholds and
which buckets show are user toggles** (the `min_materiality` / `event_types`
criteria) — so nothing topical is hardcoded.

### 3.4 Trial monitor worker (new, on the existing landscape sync cadence)
For each tracked NCT: fetch CT.gov `/api/v2/studies/{nct}/history`, normalize the
latest two versions into `trial_version`, diff them, write graded `trial_change`
rows, generate `so_what`, render the material ones as `content_type=trial_update`
feed items (with correct `event_date`), and roll material changes into `Signal` /
alerts.

### 3.5 Feed read path ([api/feed.py](pharma_ci/app/api/feed.py))
- Resolve active `feed_view` (personal overlay on team baseline) → apply
  `criteria` + `feed_mute` as SQL filters.
- **Order by `COALESCE(event_date, published_at, scraped_at) DESC`**, tie-break by
  materiality.
- Return materiality, content_type, source_tier, so_what, provenance per item.

---

## 4. API surface (mirrors existing feed_config endpoints)
```
GET    /feed/{key}/views                  list (team + my personal)
POST   /feed/{key}/views                  create saved view
PUT    /feed/{key}/views/{id}             update criteria
DELETE /feed/{key}/views/{id}
GET    /feed/{key}?view={id}              feed, filtered by a view  (extends current)
GET    /feed/{key}/muted                  the muted shelf
POST   /feed/{key}/mute                   mute article/rule/source/entity (+reason)
DELETE /feed/{key}/mute/{id}              un-mute (audited)
GET    /feed/{key}/criteria-options       catalogue of toggle options (event types,
                                          statuses, phases, tiers) for the UI
GET    /trials/{nct}/changes              per-trial change timeline (trajectory)
GET    /feed/{key}/trial-changes          material trial changes for a feed
GET    /assets/{asset}/trial-activity     roll-up (changes by asset/competitor)
```

---

## 5. Screen-by-screen UI spec

### 5.1 Feed page ([FeedPage.tsx](src/news/FeedPage.tsx))
- **View selector** in the header: `Leadership brief` (high materiality only) ·
  `Deep monitoring` (all) · `Competitor X watch` · custom — dropdown, with a gear
  to open the console.
- **Each row** gains: a **materiality badge** (color by score), a **content-type
  chip** (News / Trial update / Filing), the **source-tier** label, an **event
  date with year** (fix [components.tsx `fmtDate`](src/news/components.tsx#L20)),
  the **so-what** line (from `competitive_implications` / change `so_what`), and a
  **provenance/verify** link. A "⋯ → Mute this / Mute source / Mute event type
  (with reason)" action.
- A subtle **"N items muted in this view — review"** link → muted shelf.

### 5.2 Coverage & Materiality Console (new page, modeled on AlertCriteriaPage)
Layered tick sections, each a checkbox grid:
1. **Coverage universe** — my assets · competitor set · MOA classes · indication
   sub-segments. (Backed by existing assets/watchlist + competition groups.)
2. **Relevance gate** — ☑ require subject match · ☑ exclude mention-only · scope
   (my assets / indication / all).
3. **Materiality & event taxonomy** — regulatory / clinical / pipeline /
   commercial / corporate / safety buckets + a `min materiality` slider.
4. **Content type** — News · Trial updates · Filings · Conference/IR.
5. **Trial status & phase** (enabled when trials on) — Recruiting / Active /
   Completed / Terminated… · Phase 1-4.
6. **Source trust** — Tier 1 / 2 / 3 toggles.
7. **Recency & dating** — window preset + hide-undated + hide edit-date-only.
8. Header toggle: **Team baseline** vs **My overlay**; **Save as view**.

### 5.3 Muted shelf (new)
Table of what the active view hides: target, reason, who/when, one-click un-mute.
The credibility-insurance screen.

### 5.4 Trial change card (new, used in feed + trial detail)
- Diff table: field · was → now · magnitude (e.g. `Enrollment 300 → 150 (−50%)`,
  `Primary completion Mar'26 → Sep'26 (slipped 6 mo)`, `Sites 14 → 16 (+Boston,
  +Berlin)`, `Status Recruiting → Terminated`).
- **So-what** line beneath.
- **Provenance**: "Compared CT.gov v7 (12 May) → v8 (5 Jun)" with a link.
- **Trajectory** sparkline/timeline: prior changes for this NCT (3 slips = troubled
  program).

### 5.5 Asset / competitor roll-up (new tab on Entities/Intelligence)
"This quarter, Competitor X: 2 trials advanced, 1 site expansion, 1 slip, 0
terminations" — aggregates `trial_change` by asset/competitor.

---

## ✅ Build status (2026-06-06)
- **Phase 0 — DONE & tested** (event_date sort, materiality, subject_match, title hygiene, lenses foundation).
- **Phase 1 — DONE & tested** (read-time view filter + lens selector + 3 presets).
- **Phase 2 — DONE & tested** — Coverage & Materiality console (`src/news/CoveragePage.tsx`), muted shelf
  (`MutedShelfPage.tsx`) + row-level mute, views/mutes API. Test: `tests/phase2-coverage-test.mjs` (ALL GREEN).
- **Phase 3 — DONE & tested** — `app/trial_diff.py` (pure differ, unit-green via `scripts/check_trial_diff.py`),
  `app/trial_history.py` (CT.gov `/api/int/.../history` client + recorder), `trial_versions`/`trial_changes`
  models, `app/api/trial_changes.py` (timeline / feed changes / asset roll-up / on-demand detect),
  `src/news/TrialChangesPage.tsx`, Celery `detect_trial_changes` task + daily beat. Backfilled 132 real changes
  (incl. 12 terminations, 6 PCD slips). Test: `tests/phase3-trial-changes-test.mjs` (ALL GREEN).
- Phase 4 (roll-up dashboards, alerts, Morning-Brief integration) — not yet built.

## 6. Phasing (each milestone shippable + Playwright-green)
- **Phase 0 — Data integrity (quiet win).** event_date column + sort by it + year
  in fmtDate; CT.gov `query.cond`/`query.intr`; ingestion relevance gate
  (exclusion-criteria drop); title sanitization; fix mislabeled source.
  _Outcome: AUD/ALD become real; backdating gone._
- **Phase 1 — Read-time filter + view selector (MVP).** `feed_view` + criteria
  JSONB applied in `_feed_rows`; one "Leadership brief" + "Deep monitoring" preset.
- **Phase 2 — Full Console + muted shelf + team/personal.** The layered tick UI,
  coverage universe, materiality slider, audited mutes.
- **Phase 3 — Trial Change Intelligence.** `trial_version` + `trial_change` +
  history fetch + diff + grading + so-what; trial change card.
- **Phase 4 — Roll-ups, alerts, briefing integration.** asset/competitor roll-up;
  material changes → Signal/alerts; saved views feed the Morning Brief.

---

## 7. Open decisions / risks
- **Scoping — DECIDED: single shared config.** v1 has one shared coverage/view
  config per feed (no personal overlays / no `owner_user_id`). `feed_view` and
  `feed_mute` drop the `scope`/`owner` columns for now; personal overlays are a
  later add.
- **Materiality — DECIDED: transparent rules + LLM so-what.** Score from
  event-type/source-tier/priority/subject-match rules (visible & tunable); LLM
  only writes the `so_what` sentence. No black-box score.
- **Start point — DECIDED: Phase 0 + Phase 1 together.**
- **CT.gov history volume/rate** — cap to tracked NCTs; diff only latest two
  versions; cache `trial_version` by content_hash.
- **Backfill** — Phase 0 needs a one-time `event_date` backfill and re-tag of
  existing rows; the off-topic AUD/ALD rows get re-filtered (muted, not deleted).
- **Migrations** — these new tables must go into the init chain / Alembic, not
  just `exec`-created (see [[out-of-init-tables]]).

---

## 8. Test plan (per phase: Playwright UI + DB asserts)
- **P0:** feed ordering is monotonic by event_date (0 regressions); AUD/ALD show
  0 exclusion-criteria-only trials; no `{{` titles; dates show year.
- **P1:** switching views re-filters live; "Leadership brief" shows only
  materiality ≥ threshold.
- **P2:** mute → item leaves view, appears on shelf, un-mute restores; team vs
  personal isolation.
- **P3:** seed a known NCT version pair → diff renders correct field changes +
  magnitudes; cleanup edits produce no feed item.
- **P4:** material termination raises a Signal + alert; roll-up counts match DB.

# Build-Ready Plan: Pharma Congress Coverage

**Platform:** PharmaPulse CI · **Author:** Lead Architect · **Date:** 2026-06-30 · **Status:** For approval before build

---

## 1. What the client means

"Congress coverage" in pharma competitive intelligence is the systematic, time-boxed monitoring of a major medical conference — **ASCO, ASH, ESMO, AACR, SABCS, EASL/AASLD, ADA, ACC/AHA, EHA, JPMorgan** — to extract intelligence on competitors' assets and the evolving standard of care. It runs in three phases:

1. **Pre-congress** — build a watch-list from the published session program and abstract titles (titles release ~2–4 weeks ahead; full abstracts are embargoed until a fixed date/time).
2. **During** — capture the actual disclosed data the moment embargoes lift: efficacy/safety numbers (ORR, PFS, OS, hazard ratios, p-values, AE rates) from posters, orals, and especially **late-breaking abstracts (LBAs)** and plenary/Presidential sessions; triage which readouts matter to the franchise.
3. **Post-congress** — synthesize what changed for each competitor's pipeline, how the landscape and standard of care shifted, share-of-voice each company captured, and how KOLs and sell-side analysts reacted.

The deliverable is a rapid **congress readout** that distinguishes genuinely practice-changing data (a positive Phase 3, a head-to-head, a new safety signal) from incremental updates (longer follow-up, subgroups).

**Can this platform do it? YES.** Congress data is a *parallel structured information stream* that fits the existing source-agnostic funnel (`fetch → keyword-gate → DeepSeek relevance → Ollama bge-m3 dedup → article_feeds → feed read`) with **zero new pipeline stages**. The killer fit: the CT.gov **trial-change inline-attach vertical** (shipped 2026-06-30 per `MEMORY/ctgov-feed-change-surfacing`) is the exact 5-layer template — swap **NCT id** for **meeting_code + abstract_number**, and an abstract's structured payload attaches *inline* onto the sponsor-PR / trade article the feed already captures, instead of spawning a noisy parallel feed.

---

## 2. What we have today

Everything congress coverage needs downstream already exists. Build on these real files:

**Ingestion funnel (source-agnostic at the candidate level)**
- `pharma_ci/crawler/clinicaltrials.py` — the connector template: emits `{url, title, published}` candidate dicts that flow through the unchanged downstream stages. A congress connector is the same shape.
- `pharma_ci/workers/crawl_tasks.py`, `feed_fetch_tasks.py`, `feed_dispatch_tasks.py` — crawl/fetch/dispatch with `select_due` / `jittered_offset` scheduling and `scraping_method` routing (`rss`/`scrapy`/`playwright`/`api`), including the stealth browser-render path for JS SPAs.
- `pharma_ci/app/filtering.py` + `pharma_ci/app/query_builder.py` — word-boundary keyword gate (`_term_pattern`, `keyword_rules`), reused verbatim.
- `pharma_ci/app/llm.py` — `relevance_gate` ('collation' profile, DeepSeek/Ollama), with tracked-areas vocab auto-injected from `indications.llm_vocab_block` (new indications need no prompt edit).
- `pharma_ci/app/embeddings.py` + `pharma_ci/app/dedup.py` — Ollama bge-m3 (1024-dim) semantic dedup at cosine 0.88. **Essential for congress week**: collapses abstract + sponsor PR + N trade write-ups of one readout into a single feed item with the `RelatedArticle` "also reported by" cluster.

**The proven inline-attach vertical (THE template) — all shipped**
- `pharma_ci/app/models/trial_change.py` — `TrialVersion` (snapshot, `uq_trial_version` on `nct_id, version_no`) + `TrialChange` (graded change, `uq_trial_change` on `nct_id, field, version_to`). The unique keys make ingest/backfill idempotent. Note `article_id` is a *logical* link (no FK — `articles` is a TimescaleDB hypertable). **Verified in source.**
- `pharma_ci/app/trial_history.py` + `pharma_ci/app/trial_diff.py` — `record_changes_for_trial()`: fetch → normalize → diff field-by-field → grade materiality 0-100 + write a "so-what".
- `pharma_ci/app/trial_change_feed.py` — read-side bridge: `extract_nct()`, `sidecars_for_ncts()`, `_sidecar_from_rows()`.
- `pharma_ci/app/api/feed.py` — `_trial_change_sidecars_for_page()` batch-attaches sidecars in `_feed_rows()`; `pharma_ci/app/api/trial_changes.py` is the dedicated read router.
- `pharma_ci/workers/intelligence_tasks.py` — `detect_trial_changes()`: builds a target set from the landscape spine + fresh feed captures, attaches diffs to the items the feed shows.
- `pharma_ci/scripts/backfill_connector_trial_changes.py` — idempotent backfill pattern.
- Frontend: `src/news/TrialChangeDiff.tsx` (shared `TrialChangeFieldRow` + `ChangeProvenance`), inline render in `src/news/ArticlePage.tsx` (~lines 406–427) and `src/news/FeedPage.tsx` (~lines 294–304), dedicated `src/news/TrialChangesPage.tsx`.

**Scoring / classification (verified anchors)**
- `pharma_ci/app/materiality.py` — `EVENT_WEIGHT` dict (line 18) already has `data_presentation: 62` and `conference: 38`; `clinical_readout: 85` for reference. `derive_content_type(url)` (line 214) is host-based. `_TIER1_HOSTS` (line 82). `is_subject(...)` (line 116) trusts the trial title for `trial_update`, treats news as always-subject.

**Data model & schema**
- `pharma_ci/app/models/article.py` — `content_type` is a **free `String(32)`** (not a DB enum), so `'congress_abstract'`/`'late_breaker'` are addable with **no migration**. `source_tier`, `event_date`, `publisher` reused as-is.
- `pharma_ci/app/models/article_feed.py` — authoritative routing plane; one article appears in every feed it belongs to (`matched_by`/`routing_basis`).
- `pharma_ci/app/models/source.py` — `SourceType` enum (regulator/company/news/clinical/patent/investor) + `source_feeds` N:M plane; `pharma_ci/app/models/intelligence.py` — `Catalyst.catalyst_type` already includes `'conference'`; `InvestigatorProfile` (name_norm KOL projection).
- `pharma_ci/app/schemas/feed.py` — `FeedNewsItem` already carries `content_type`, `event_type`, `event_date`, `source_tier`, `materiality`, `so_what`, `subject_match`, `priority`, `duplicates`, and the `trial_change` sidecar field.

**Frontend & admin (registry-driven, no-code source onboarding)**
- `src/news/SourcesPage.tsx` + `pharma_ci/app/api/sources.py` — generic add/edit form builds feed dropdowns from the live therapy-area registry; `source_feeds` lets one source feed many indications.
- `src/news/NewsApp.tsx` — `View` discriminated union + `SETTINGS_PERMISSION` map (e.g. `trialchanges` → `config.filters`).
- Seeding precedent: `pharma_ci/scripts/bc_config/` (CSV/YAML of sources + keyword terms, idempotent importers) — the durable, DB-resident config pattern.

**Already-ingested for free:** PR Newswire, GlobeNewswire, Business Wire, FDA/EMA, FierceBiotech/Pharma, Endpoints, STAT are in `DEFAULT_ALLOWED_PUBLISHERS`. "Data to be presented at [Congress]" / "data presented at [Congress]" releases — the earliest machine-readable readout — require **no new ingestion**.

---

## 3. What congress coverage needs (the gap)

| Need | Status | Notes |
|---|---|---|
| Source-agnostic candidate funnel | ✅ Have | Connector emits same dict shape as CT.gov |
| Browser-render for JS planners | ✅ Have | `scraping_method=playwright` + stealth fetcher |
| Relevance LLM w/ auto-injected vocab | ✅ Have | No prompt edit per indication |
| Semantic dedup of one readout across sources | ✅ Have | bge-m3, `RelatedArticle` cluster |
| Feed read/write + display schema | ✅ Have | `content_type` is free String |
| Sponsor-PR / IR / trade ingestion | ✅ Have | Already in allowlist |
| Inline-attach-by-identifier precedent | ✅ Have | Trial-change vertical, end-to-end |
| Congress event-type weighting | ⚠️ Partial | Add `late_breaker`/`plenary` to `EVENT_WEIGHT` |
| Content-type derivation for congress hosts | ⚠️ Partial | `derive_content_type` host branch + `_TIER1_HOSTS` |
| Keyword gate homonym precision | ⚠️ Partial | Require meeting+indication co-occurrence (#ASH/ESMO/ADA collide — see `MEMORY/feed-ingestion-pipeline`) |
| Subject-match for abstracts | ⚠️ Partial | `is_subject` needs a `congress_abstract` case |
| Seasonal crawl scheduling | ⚠️ Partial | Scheduler has no congress-calendar input; health logic would wrongly flag off-season sources |
| Congress connector(s) | ❌ Build | Per-vendor planner XHR / Playwright; PubMed/Crossref supplement route |
| Congress calendar config | ❌ Build | No canonical machine-readable global calendar; hand-curated |
| Embargo-aware gate | ❌ Build | 3 timing tiers (titles weeks early → bodies at lift → full text post-meeting); current `is_stale`/`recency_hours` can't model it |
| Structured abstract model + sidecar | ❌ Build | `CongressVersion` + `CongressAbstract`, mirror trial-change |
| Abstract↔PR↔trial join keys | ❌ Build | abstract_number extractor + asset join (NCT extractor reused) |
| Abstract-DB / supplement ingestion | ❌ Build | Paywalled bodies → PubMed/Crossref fallback |
| KOL/X live coverage | ❌ Build (optional) | No usable free X API; lowest priority |

---

## 4. Recommended approach

**Recommendation: a phased blend that starts with Option A ("Congress-as-Sources", fit 8) as Phase 1 and graduates to Option B ("CongressBeat" inline-attach vertical, fit 8) in Phase 2, with Option C's dashboards (fit 7) deferred to Phase 3.**

**Why this sequencing, and why it beats picking one option outright:**

- **Option A alone** ships in ~1 week and puts congress news inline in the indication feeds analysts already read (SABCS/ESMO → `BC_HRP`, EASL/AASLD → `MASH`), but it delivers *narrative only* — no parsed endpoints, no embargo gate, no SOV. Good as a beachhead, insufficient as the product.
- **Option C alone** (full structured capture + three dashboards + new App mode) is the richest but is a 6–8 week MVP and a multi-quarter program; building dashboards before the structured payload is reliable is premature.
- **Option B is the architectural core** and is *exactly* the trial-change playbook the team has muscle memory for and that already shipped successfully. Its 5 layers map 1:1 to real files (§2), so architecture risk is near-zero. The user-corrected pivot that made trial-change succeed — **inline attach-by-identifier rather than a separate noisy feed** — is precisely what congress week needs, because one readout explodes into abstract + PR + 3 write-ups + tweets within an hour, and bge-m3 dedup + the sidecar collapse them into one enriched story.

**So:** Phase 1 = Option A (fast value, validates keyword precision and source onboarding during a real meeting), Phase 2 = Option B (the structured inline sidecar — the franchise feature), Phase 3 = Option C dashboards (SOV / readout tracker / KOL). This front-loads value, de-risks the hard parts (planner connectors, embargo) on real traffic before committing to dashboards, and reuses the proven vertical for the part that matters most.

---

## 5. Architecture & data model

### New tables (Phase 2; mirror `trial_change.py` field-for-field)

New file `pharma_ci/app/models/congress.py`:

**`congresses`** — calendar/registry spine (the temporal control plane, surfaced as a table so the dedicated page can read it):
```
id PGUUID pk
meeting_code   String(32)  unique   # e.g. ASCO2026, ESMO2026, SABCS2025
name, host String(128), location
start_date Date idx, end_date Date
program_live_date Date              # when titles/program go live (~2-4 wks pre)
embargo_policy Text                 # human note; per-abstract embargo_at is authoritative
planner_url, abstract_db_url
status String(16)                   # scheduled | live | completed
indication_feeds ARRAY(String)      # feed_keys this congress maps to (BC_HRP, MASH, …)
created_at, updated_at
```

**`congress_abstract_versions`** — snapshot for idempotent re-ingest (clone of `TrialVersion`):
```
id pk
meeting_code String(32) idx, abstract_number String(48) idx
version_no Integer, version_date Date idx
snapshot JSONB           # title, authors, affiliation, session_type, track,
                         # endpoints, patient_n, efficacy, safety, conclusion
content_hash String(64), fetched_at
UniqueConstraint(meeting_code, abstract_number, version_no)   # ← mirrors uq_trial_version
```

**`congress_abstracts`** — graded, surfaced record (clone of `TrialChange`):
```
id pk
meeting_code String(32) idx, abstract_number String(48) idx
indication String(32) idx, asset String(512) idx, company String(512)
nct_id String(32) idx                # logical join → landscape_trials / trial_changes
title Text
session_type String(24)              # oral | mini_oral | poster | late_breaker | plenary
track String(128), presenter String(256), affiliation String(512)
field String(48)                     # endpoint | safety | n | conclusion | session_promotion
old_value/new_value Text, magnitude String(128), direction String(16)
materiality Integer idx, so_what Text
version_from/to Integer, version_from_date/to_date Date idx
embargo_at DateTime(tz)              # ← the release-timestamp gate (NEW concern)
article_id PGUUID idx                # logical (articles is a hypertable — no FK)
signal_id, detected_at idx
UniqueConstraint(meeting_code, abstract_number, version_to)   # ← mirrors uq_trial_change
```

All three are **plain tables, not hypertables**, so they carry unique constraints exactly like `trial_versions`/`trial_changes`. One additive Alembic revision (`000X_add_congress_vertical.py`) following the `0001`/`0002` style. **No enum churn**: `content_type` and `event_type` are free strings / code constants.

### How it relates to existing tables
- `congress_abstracts.nct_id` → logical join to `landscape_trials` / `trial_changes`, so "data presented at ASCO for NCT…" unifies with the CT.gov trajectory.
- `congress_abstracts.article_id` → the feed article the sidecar attaches to (same logical-link convention).
- `congresses.indication_feeds` → existing `feed_key` routing; abstracts surface in those indication feeds via `article_feeds`.
- Phase 3: `InvestigatorProfile` gains `congress_abstract_count`, `last_congress` — CT.gov KOLs and congress presenters unify in one `name_norm` projection.

### New ingestion path
- `pharma_ci/crawler/congress.py` (modeled on `clinicaltrials.py`): per-vendor planner connectors — sniff the Cadmium/Confex/EventScribe **XHR JSON** endpoint first (structured `session_id`, `abstract_number`, `session_type`, time, track, author); fall back to the existing `scraping_method=playwright` + stealth browser-render path when no JSON is reachable. **Plus** the journal-supplement route reusing `pharma_ci/crawler/pubmed.py` (poll PubMed + Crossref on the meeting's supplement ISSN / conference DOI prefix once embargo lifts) for clean structured records without scraping.
- `pharma_ci/app/congress_history.py` (clone of `trial_history.py`): `record_changes_for_abstract()` — fetch → normalize to the version snapshot → diff vs prior version (title-only → full-abstract → post-meeting update = the 3 timing tiers) → grade materiality + so-what → idempotent upsert via the unique key. A never-raising `compute_changes_for_abstract()` wrapper mirrors `compute_changes_for_trial`.
- `detect_congress_abstracts()` task in `pharma_ci/workers/intelligence_tasks.py` (clone of `detect_trial_changes`): target set = congresses in their live window + congress-host articles captured in last N days; embargo-aware (won't persist a surfaced row until `embargo_at`); runs daily, intensifying inside each congress window (driven by `congresses` dates). New `'congress'` pacing scope.

### Congress calendar
Hand-curated `pharma_ci/scripts/congress_config/congresses.yaml` (bc_config-style) is the source of truth seeded into the `congresses` table: per congress — name, host, dates, `program_live_date`, embargo policy, planner URL, abstract-DB URL, mapped `indication_feeds`. Drives crawl windowing (heavy crawl only in program-live + meeting window; idle otherwise) and **suppresses off-season health-degradation alerts** for seasonal sources.

### Relevance / tagging
- `EVENT_WEIGHT` additions in `materiality.py`: `late_breaker: 84`, `plenary_presentation: 82`, `oral_presentation: 68`, `congress_abstract: 62`, `poster_presentation: 50`, `encore_presentation: 35` (so re-presented data isn't over-weighted). Keep `conference: 38` for booth/non-data.
- `derive_content_type()` gains a host branch for tracked congress/abstract-DB domains (`asco.org`, `esmo.org`, `ashpublications.org`, OncologyPRO, `easl.eu`) → `'congress_abstract'`; same hosts appended to `_TIER1_HOSTS`.
- `is_subject()` gains a `congress_abstract` case (reuse `indications.keyword_terms_for` registry scan against title+abstract) so off-topic abstracts get the mention-only cut.
- `app/llm.py RELEVANCE_CRITERIA` gains a one-paragraph congress clause ("for conference abstracts/presentations, relevant if it is a trial readout, endpoint result, late-breaker, or safety signal in a tracked area"); tracked-areas vocab still auto-injects.
- **Homonym defense (mandatory):** keyword rules require meeting-name/hashtag **co-occurrence** with an indication+asset term — directly applying the documented bare-acronym starvation lesson.

### Embargo gate (the one genuinely new rule)
`congress_feed.sidecars_for_refs()` filters `embargo_at <= now()`, so titles ingest immediately but numbers never surface before the session minute. One WHERE clause, no new stage.

---

## 6. Build plan, phased

### Phase 1 — MVP: Congress-as-Sources (~1 week, S–M)
**Scope:** Congress news rides the existing funnel as `content_type='congress'` into existing indication feeds, with a per-feed "Congress" lens. No new tables, no structured payload, no embargo scheduler.

**Files to touch (real paths):**
- `pharma_ci/app/models/source.py` — add `congress` value to `SourceType` enum (+ 1-line `ALTER TYPE … ADD VALUE` Alembic).
- `pharma_ci/app/materiality.py` — add congress weights to `EVENT_WEIGHT` (~5 lines); append congress hosts to `_TIER1_HOSTS` (~6 entries); add `derive_content_type_ex(url, event_type, keyword_tab)` helper.
- `pharma_ci/workers/enrich_tasks.py` (~line 333) — set `content_type='congress'` when LLM `event_type` is a congress type OR the surfacing rule came from a new `conference` keyword tab (~8 lines).
- `pharma_ci/app/llm.py` — append congress clause to `RELEVANCE_CRITERIA` (~6 lines).
- `pharma_ci/app/api/feed_views.py` `criteria-options` — add `'congress'` to content_types catalogue (~1 line).
- `pharma_ci/app/api/feed_config.py` — allow `'conference'` in the `tab` set (~2 lines).
- `src/news/api.ts` — widen `KeywordTab` to add `'conference'`; add `'congress'` to criteria handling.
- `src/news/FeedPage.tsx` `ContentTypeChip` (~line 409) — add `'congress'` chip.
- New `pharma_ci/scripts/congress_config/` — `congresses.csv` (sources) + `congress_keyword_terms.txt`, idempotent importer (patterned on `bc_config`); seed a system "Congress" `FeedView` per enabled indication.

**Demoable outcome:** During (or replaying) a live meeting, congress PRs/abstracts/trade coverage appear inline in `BC_HRP` and `MASH` feeds, tagged "Congress", with materiality badges, so-what, and the "Also reported by N sources" dedup cluster; a one-click "Congress" lens isolates them.

### Phase 2 — CongressBeat: structured inline sidecar (~5–7 weeks, L)
**Scope:** The franchise feature — capture structured abstract data and attach it inline by `meeting_code+abstract_number`/`nct_id`, mirroring trial-change end-to-end. Adds the embargo gate.

**Files (new unless noted):**
- Models: `pharma_ci/app/models/congress.py` (`Congress`, `CongressAbstractVersion`, `CongressAbstract`); Alembic `000X_add_congress_vertical.py`.
- Ingest/detect: `pharma_ci/crawler/congress.py`; `pharma_ci/app/congress_history.py`; extend `pharma_ci/workers/intelligence_tasks.py` (`detect_congress_abstracts`, beat wiring); extend `pharma_ci/crawler/pubmed.py` usage for the supplement route.
- Read-side: `pharma_ci/app/congress_feed.py` (`extract_meeting_ref`, `sidecars_for_refs`, `_sidecar_from_rows`, reuse `extract_nct`); extend `pharma_ci/app/api/feed.py` (`_congress_sidecars_for_page` beside `_trial_change_sidecars_for_page`); extend `pharma_ci/app/api/articles.py` (ArticleDetail attach); extend `pharma_ci/app/schemas/feed.py` (`CongressAbstractField`, `CongressAbstractSidecar`, `FeedNewsItem.congress_change`).
- API router: `pharma_ci/app/api/congress.py` (`GET /congress`, `GET /congress/{meeting_code}/abstracts`, `GET /feed/{indication}/congress-abstracts`, `GET /assets/{asset}/congress-activity`, `POST /abstracts/{meeting_code}/{abstract_number}/detect`); register beside trial_changes router.
- Frontend: `src/news/CongressAbstractDiff.tsx` (mirror `TrialChangeDiff.tsx`); inline blocks in `src/news/ArticlePage.tsx` (~after line 427) and `src/news/FeedPage.tsx` (~beside line 304); `src/news/CongressPage.tsx` (mirror `TrialChangesPage.tsx`); `src/news/NewsApp.tsx` (`'congress'` screen + `config.congress` permission); `src/news/api.ts` sidecar types + methods.
- Backfill: `pharma_ci/scripts/backfill_connector_congress_abstracts.py` (mirror `backfill_connector_trial_changes.py`).
- Config: `pharma_ci/scripts/congress_config/congresses.yaml` → seed `congresses` table.

**Demoable outcome:** A sponsor-PR feed item for an ASCO/ESMO readout shows an inline card — abstract #, session type (LBA/oral), presenter, primary endpoint with numbers (ORR/PFS/OS, N), and "Presented at ESMO 2026 · LBA4 · Oral" provenance — collapsed with the trade write-ups into one story; embargoed numbers stay hidden until lift; a dedicated Congress page groups abstracts by congress/session.

### Phase 3 — Dashboards (rich) (~2–3 weeks on top, M–L)
**Scope:** Option C's analyst deliverables.
- Aggregation endpoints in `pharma_ci/app/api/congress.py`: `GET /congress/{id}/share-of-voice` (abstract counts by company × session_type), `GET /congress/{id}/readout-tracker` (expected-vs-actual per asset; missing readout = signal), `GET /congress/{id}/kol`.
- `pharma_ci/app/models/intelligence.py` — extend `InvestigatorProfile` (+`congress_abstract_count`, `last_congress`); fold congress presenters into the projection.
- `src/App.tsx` — new `appMode='congress'` hosting ShareOfVoice / ReadoutTracker / KOLMonitor panels.

**Demoable outcome:** A congress dashboard: stacked SOV bars by company, an expected-vs-actual competitor readout grid, and a presenter/KOL leaderboard.

---

## 7. Data sourcing strategy (honest about limits)

| Layer | Source | How ingested | What you get | Limits |
|---|---|---|---|---|
| Earliest signal (free) | Sponsor PR / IR / newswires | **Already crawled** (allowlist) — add congress keywords | Sponsor's spun topline + management quotes, embargo-timed | Selective/biased; sponsor's framing |
| "What mattered" | Endpoints, Fierce, STAT, BioPharma Dive | Already crawled; add meeting names/hashtags to Google-Alert queries | Expert-filtered context, KOL reaction, head-to-head read-through | Minutes-to-hours lag; partially paywalled (STAT/Endpoints) |
| Curation/embargo timing | Society newsrooms (ASCO/ESMO/ASH press programs) | RSS/Scrapy as `source_type=news` | Which abstracts are practice-changing; embargo lift times | Editorial, not raw data |
| Session skeleton | Congress planners (Cadmium/Confex/EventScribe) | New connector: XHR JSON first, Playwright fallback | titles, abstract #, session type, time, track, presenter | JS SPAs; XHR endpoints change yearly/per-vendor; ~93% generic-extraction failure risk (`MEMORY/scrapy-listing-extraction-broken`) |
| The actual science | Abstract DBs / journal supplements (Blood, Annals of Onc, Cancer Research, J Hepatology, Diabetes) | **PubMed/Crossref supplement poll** (`crawler/pubmed.py`) post-embargo; secondary browser-render | Abstract body, endpoints, efficacy/safety numbers, N, comparator | **Often login/paywall-gated** (ASCO Meeting Library); LBAs embargoed to the session minute; full text sometimes only post-meeting |
| KOL / X (optional) | X API v2 / social-listening vendor | Phase 3+ only | Real-time first impressions | No usable free X API; ToS/IP fragile; high noise; needs handle→expert resolution |

**Honest bottom line:** the **structured efficacy/safety numbers** are the highest value and the **hardest to get reliably** — they're embargoed, often paywalled, and behind brittle planners. The pragmatic capture order is: sponsor PR topline (free, earliest) → trade synthesis (free, "what mattered") → PubMed/Crossref supplement (clean, structured, but lags embargo) → planner XHR (skeleton). Plan for **payload gaps** on paywalled abstracts; don't promise full numbers for every readout.

---

## 8. Risks, unknowns, and decisions needed from the user

**Key product decision — inline-tagging vs dedicated Congress page:** The platform's proven, user-validated pattern is **inline attach-by-identifier** (the trial-change pivot). Recommendation: congress data attaches **inline** onto the feed items already captured (Phase 2), **plus** a thin dedicated Congress page for the calendar/trajectory view (mirror `TrialChangesPage.tsx`) — *not* a separate noisy parallel feed. **Confirm this is the desired model.**

**MVP scope decision:** Approve the phased blend (Phase 1 narrative-only in ~1 week → Phase 2 structured sidecar)? Or skip Phase 1 and go straight to the structured vertical (higher value, 5–7 weeks before anything ships)?

**Which TAs/congresses to start with:** Given the client's existing `BC_HRP` (breast cancer) and `MASH` focus, recommended starter set: **SABCS + ESMO + ASCO → BC_HRP**, and **EASL + AASLD → MASH**. **Confirm the priority list and whether oncology-broad (ASH/AACR/ASCO GI/GU) is in or out of the first build.**

**Other risks/unknowns:**
- **Planner connector fragility** — XHR endpoints change yearly/per-vendor; budget per-congress maintenance each year. Mitigate by leaning on PubMed/supplement + sponsor PR where planners resist.
- **Embargo correctness** — surfacing a number early is a compliance/accuracy risk; the `embargo_at` gate must be right, and dates are hand-curated. **Decision:** is a conservative "suppress unless explicitly cleared" default acceptable (may delay a few items)?
- **Calendar maintenance** — no canonical machine-readable global congress calendar; the `congresses.yaml` is hand-maintained. Who owns keeping it current?
- **Sibling-abstract false-merge** — two arms/subgroups of one trial can collapse under embeddings; the `meeting_code+abstract_number+nct_id` keys mitigate but don't fully solve. Tuning during a live congress is expected.
- **Homonym noise** — `#ASH`/`ESMO`/`ADA`/`AHA` collide; keyword rules must require meeting+indication co-occurrence (ongoing analyst tuning).
- **Paywalled abstracts** — accept payload gaps, or budget for paid abstract-DB/social-listening access? **Decision needed.**
- **KOL/X coverage** — out of scope until a paid X API or vendor is funded. **Confirm deferral.**

---

## 9. Effort & sequencing summary

| Phase | Deliverable | Effort | Key new files | Demoable outcome |
|---|---|---|---|---|
| **1** | Congress-as-Sources: inline congress news in existing feeds + "Congress" lens | **S–M, ~1 wk** | `congress_config/` seed; edits to `materiality.py`, `enrich_tasks.py`, `llm.py`, `source.py`, `FeedPage.tsx`, `api.ts` | Congress PRs/trade coverage inline in BC_HRP/MASH, tagged + deduped |
| **2** | CongressBeat: structured abstract sidecar (inline attach-by-id) + dedicated Congress page + embargo gate | **L, ~5–7 wks** | `models/congress.py`, `crawler/congress.py`, `congress_history.py`, `congress_feed.py`, `api/congress.py`, `CongressAbstractDiff.tsx`, `CongressPage.tsx`, backfill | Inline endpoint/N/session-type card on the readout's feed item; collapsed cluster; Congress page |
| **3** | Dashboards: share-of-voice, readout tracker, KOL monitor | **M–L, ~2–3 wks** | `api/congress.py` agg endpoints; `App.tsx` congress mode; `InvestigatorProfile` ext | SOV bars, expected-vs-actual grid, KOL leaderboard |

**Total to rich vertical:** ~8–11 weeks for one engineer, front-loaded so value ships in week 1 and the structured franchise feature lands by ~week 7. Each additional congress beyond the first is ~2–4 days of connector/config, not new architecture.

**Architecture risk: LOW** — Phase 2 is a near-clone of the shipped CT.gov trial-change vertical; every layer has a concrete real-file template. **Highest residual risk is upstream data acquisition** (JS planners, embargo timing, paywalled bodies), not the platform integration.

---

**Approval requested on:** (1) inline + thin-page model over a separate feed; (2) phased blend vs straight-to-structured; (3) starter congress/TA list (recommended: SABCS/ESMO/ASCO→BC_HRP, EASL/AASLD→MASH); (4) embargo conservative-default; (5) accept paywall payload gaps and defer X/KOL.

**Relevant files (absolute paths):**
- `c:\Dikshant\Platform\pharmapulse-ci v5\pharma_ci\app\models\trial_change.py`
- `c:\Dikshant\Platform\pharmapulse-ci v5\pharma_ci\app\trial_change_feed.py`
- `c:\Dikshant\Platform\pharmapulse-ci v5\pharma_ci\app\trial_history.py`
- `c:\Dikshant\Platform\pharmapulse-ci v5\pharma_ci\app\materiality.py`
- `c:\Dikshant\Platform\pharmapulse-ci v5\pharma_ci\crawler\clinicaltrials.py`
- `c:\Dikshant\Platform\pharmapulse-ci v5\pharma_ci\app\api\feed.py`
- `c:\Dikshant\Platform\pharmapulse-ci v5\pharma_ci\app\api\trial_changes.py`
- `c:\Dikshant\Platform\pharmapulse-ci v5\pharma_ci\workers\intelligence_tasks.py`
- `c:\Dikshant\Platform\pharmapulse-ci v5\pharma_ci\workers\enrich_tasks.py`
- `c:\Dikshant\Platform\pharmapulse-ci v5\pharma_ci\app\models\article.py`
- `c:\Dikshant\Platform\pharmapulse-ci v5\src\news\TrialChangeDiff.tsx`
- `c:\Dikshant\Platform\pharmapulse-ci v5\src\news\TrialChangesPage.tsx`
- `c:\Dikshant\Platform\pharmapulse-ci v5\pharma_ci\scripts\bc_config\` (seeding precedent)

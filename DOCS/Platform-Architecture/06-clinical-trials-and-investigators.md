# Clinical Trials, Change Tracking & Investigators
> As of 2026-06-18. Part of the PharmaPulse CI Platform Architecture handbook.

## In one paragraph (plain English)
This part of the platform is a living map of every clinical trial that matters to us and the people who run them. Clinical trials are the multi-year studies drug companies run to prove a medicine works; their public records (status, how many patients, when results are expected, who the doctors are) change constantly, and each change is a competitive tell. The platform pulls those records from the world's trial registries, takes a dated "photograph" of each trial every time it changes, and compares yesterday's photo with today's to spot meaningful moves — a trial getting cancelled, results slipping six months, enrollment getting cut. It also builds a profile of each lead doctor (the "investigator") so we can see who the key opinion leaders are. On top of all this sits a saved-search language (PQL) that lets a user say "show me all Phase 3 MASH trials recruiting" once and get alerted whenever the answer changes.

## Why it exists
In competitive intelligence, the single richest free source of signal is the public clinical-trials registry. When a rival quietly changes "Recruiting" to "Terminated," or pushes their primary-results date from Q2 to Q4, that is a strategic event worth thousands of dollars to know early — but those edits happen on a government website with no notification, buried in dense JSON. The business need is threefold: (1) **never miss a meaningful trial change** for a tracked indication, with a plain-English "so-what"; (2) **let a non-analyst slice the trial and investigator universe** ("late-stage GLP-1 trials", "top KOLs in MASH") and save that slice as a standing watch; (3) **profile the investigators** so business-development and medical-affairs teams can find and rank the doctors who run the trials. This subsystem delivers all three.

## How it works, step by step

There are three loosely-coupled engines here: **ingestion** (get the trials), **change tracking** (diff them over time), and **screening** (let users query and watch them). Plus investigator profiling, which is derived from the trials.

```
  ClinicalTrials.gov v2 API          CTIS (EU)      ICTRP (WHO)      FDA AdComm
  (primary source, daily 04:40)      (weekly)       (weekly)         (weekly)
            │                            │              │                │
            ▼                            ▼              ▼                ▼
   sync_landscape  ─────────►  landscape_trials   TrialRegistryRef   Catalyst
   (fetch_landscape_studies)   trial_status_history  (cross-ref by    (regulatory
            │                   trial_investigators   NCT only)        calendar)
            │                            │
            │                            ▼
            │                  refresh_investigator_profiles
            │                  (→ investigator_profiles)
            ▼
   detect_trial_changes (daily 05:40)
   record_changes_for_trial → fetch CT.gov per-study HISTORY
            │
            ▼
   normalize_snapshot → diff_snapshots → grade   (app/trial_diff.py)
            │
            ▼
   trial_versions (the photos)  +  trial_changes (graded diffs w/ "so-what")
            │
            ▼
   Feed / Trial page / Asset roll-up   ───►   Monitors + Alert rules  ──► the bell
```

1. **Ingest the trial spine.** The daily `sync_landscape` Celery task (scheduled 04:40 UTC, [celery_app.py](pharma_ci/workers/celery_app.py)) calls `fetch_landscape_studies` in [clinicaltrials_landscape.py](pharma_ci/app/clinicaltrials_landscape.py). For each enabled indication it queries the **CT.gov v2 API** (`https://clinicaltrials.gov/api/v2/studies`) using `query.cond=` (condition), filtered to interventional Phase 1-4 studies, sorted newest-update-first. Each study is parsed into a `landscape_trials` row (asset, sponsor, phase, status, dates, enrollment, site count) plus a `trial_status_history` snapshot (only written when status/phase changes) and `trial_investigators` rows (the overall officials / principal investigators).

2. **Snapshot and diff each trial over time.** The daily `detect_trial_changes` task (05:40 UTC, after the landscape sync) walks the most-recently-synced trials and calls `record_changes_for_trial` in [trial_history.py](pharma_ci/app/trial_history.py). For each trial it fetches CT.gov's **per-study version history** (`/api/int/studies/{nct}/history`), which lists every version with the date and which modules changed. It detects every status transition across the whole history cheaply, and for the **last two versions** it pulls the full documents and runs the diff engine.

3. **Normalize → diff → grade.** [trial_diff.py](pharma_ci/app/trial_diff.py) does the actual comparison in three pure (side-effect-free, unit-testable) steps. `normalize_snapshot` extracts the ten competitively-meaningful fields. `diff_snapshots` compares old vs new field-by-field, computing magnitude and direction (e.g. enrollment "-30%", a date that "slipped 6 mo"). `grade` assigns a **materiality score 0-100** and writes a plain-English **"so-what"** sentence (e.g. a TERMINATED status scores 95 with "Program halted — likely whitespace opening"). This is rules-based, not a black box.

4. **Persist as versions + changes.** Snapshots land in `trial_versions`; each graded change becomes a `trial_changes` row. Writes are **idempotent**: the unique key `(nct_id, field, version_to)` means re-running the detector creates zero duplicates.

5. **Surface and alert.** `trial_changes` feed three read surfaces (the per-trial timeline, the per-indication feed, the per-asset roll-up — [trial_changes.py](pharma_ci/app/api/trial_changes.py)) and the composed trial page ([trial_page.py](pharma_ci/app/api/trial_page.py)). Separately, **monitors** (saved screens) re-run on a cadence and emit a `Signal` into the alert bell when a watched trial flips terminal ([monitors.py](pharma_ci/app/monitors.py)).

6. **Profile investigators.** `refresh_investigator_profiles` ([investigator_profiles.py](pharma_ci/app/investigator_profiles.py)) rolls the per-trial `trial_investigators` rows up into one `investigator_profiles` row per person — trial count, max phase, indications, sponsors, and a **degree-centrality** score (how connected they are in the co-investigator network). It runs on every landscape sync.

7. **Let users query it all.** The **screening engine** ([screening/](pharma_ci/app/screening/)) compiles a declarative filter into safe SQL over either `landscape_trials` (trials) or `investigator_profiles` (investigators). **PQL** ([pql.py](pharma_ci/app/pql.py)) is a one-line text query language that compiles to the same engine.

## Key components & files

| Component | What it does | Where it lives (file) |
|---|---|---|
| Trial diff engine | Pure functions: `normalize_snapshot` → `diff_snapshots` → `grade`. Turns two CT.gov versions into graded, interpreted changes with a "so-what" | [trial_diff.py](pharma_ci/app/trial_diff.py) |
| Change recorder | Fetches CT.gov per-study history, detects status transitions + deep-diffs the last two versions, idempotently writes versions + changes | [trial_history.py](pharma_ci/app/trial_history.py) |
| Change models | `TrialVersion` (a snapshot at a CT.gov version) and `TrialChange` (one graded diff). Unique keys make writes safe to re-run | [models/trial_change.py](pharma_ci/app/models/trial_change.py) |
| Change API | `/trials/{nct}/changes`, `/feed/{indication}/trial-changes`, `/assets/{asset}/trial-activity`, `POST /trials/{nct}/detect-changes` | [api/trial_changes.py](pharma_ci/app/api/trial_changes.py) |
| Trial page API | The composed trial page: header, status timeline, investigators, latest snapshot, change summary; plus `/trials/{nct}/forecast` (explainable probability-of-success) | [api/trial_page.py](pharma_ci/app/api/trial_page.py) |
| Trial graph builder | Links trials → companies/assets/people in the knowledge graph; infers `competes_with` edges from shared indication + MoA + comparable phase | [trial_graph.py](pharma_ci/app/trial_graph.py) |
| CT.gov landscape ingest | Pulls the trial spine from CT.gov v2 (`query.cond`), writes `landscape_trials` + status history + investigators | [clinicaltrials_landscape.py](pharma_ci/app/clinicaltrials_landscape.py) |
| CT.gov bookmark connector | Translates a bookmarked `search?term=`/`cond=` URL into a v2-API "new trial activity" monitor; recency-filtered | [crawler/clinicaltrials.py](pharma_ci/crawler/clinicaltrials.py) |
| Investigator projection | Rebuilds `investigator_profiles` (one row per person) from `trial_investigators`, with degree centrality | [investigator_profiles.py](pharma_ci/app/investigator_profiles.py) |
| Investigator API | `/investigators/{name}` (profile + trials + top co-investigators), `POST /investigators/refresh` | [api/investigators.py](pharma_ci/app/api/investigators.py) |
| Screening model + schema | Declarative filter model + the per-entity schema registry (which fields/ops are allowed for `trial` and `investigator`) | [screening/model.py](pharma_ci/app/screening/model.py) |
| Screening compiler | Compiles the validated filter tree to a parameterized SQLAlchemy boolean expression (no SQL injection, no arbitrary columns) | [screening/compile.py](pharma_ci/app/screening/compile.py) |
| Screening executor | Runs the compiled screen: count, sort, paginate, facet; applies tenant entitlement scoping | [screening/run.py](pharma_ci/app/screening/run.py) |
| Screening API | `POST /screen`, `GET /screen/schema/{entity}`, `POST /pql`, `GET /pql/help` | [api/screening.py](pharma_ci/app/api/screening.py) |
| PQL parser | The text query language ("trials phase>=2 and indication=MASH …") → a `ScreenRequest`, with character-position errors | [pql.py](pharma_ci/app/pql.py) |
| Monitor engine | Re-runs a saved screen on a cadence, diffs results (added/removed/field-change), emits a `Signal` on a terminal flip | [monitors.py](pharma_ci/app/monitors.py) |
| Registry API | `/trials/{nct}/registries`, `/registries/summary`, `POST /registries/sync` (EU CTIS + WHO ICTRP coverage) | [api/registries.py](pharma_ci/app/api/registries.py) |
| CTIS adapter | EU Clinical Trials Information System public-search adapter; degrades to `[]` on failure | [workers/registries/ctis.py](pharma_ci/workers/registries/ctis.py) |
| ICTRP adapter | WHO registry XML adapter; harvests `Secondary_ID` NCT cross-refs (currently access-gated → no-op) | [workers/registries/ictrp.py](pharma_ci/workers/registries/ictrp.py) |
| Registry sync task | Weekly sync of both registries; conservative NCT-only cross-ref linking; never writes to `landscape_trials` | [workers/registry_tasks.py](pharma_ci/workers/registry_tasks.py) |
| FDA AdComm task | Weekly scrape of the FDA Advisory Committee calendar → authoritative regulatory catalysts | [workers/regulatory_tasks.py](pharma_ci/workers/regulatory_tasks.py) |
| Intelligence task orchestration | Celery tasks: `sync_landscape`, `detect_trial_changes`, `refresh_catalysts`, `position_watch`, etc. | [workers/intelligence_tasks.py](pharma_ci/workers/intelligence_tasks.py) |
| Frontend: trial page | The trial detail page UI | [trials/TrialPage.tsx](src/trials/TrialPage.tsx) |
| Frontend: change widget | Per-trial graded diffs (field, old→new, materiality, so-what) + "Detect changes now" button | [trials/TrialChangeDiffWidget.tsx](src/trials/TrialChangeDiffWidget.tsx) |
| Frontend: forecast card | The explainable probability-of-success card | [trials/TrialForecastCard.tsx](src/trials/TrialForecastCard.tsx) |
| Frontend: investigator page | KOL profile + their trials + co-investigators | [investigators/InvestigatorPage.tsx](src/investigators/InvestigatorPage.tsx) |
| Frontend: screener | The generic screening grid + trial/investigator views + create-monitor modal | [screening/Screener.tsx](src/screening/Screener.tsx), [screening/CreateMonitorModal.tsx](src/screening/CreateMonitorModal.tsx) |

## Key concepts & terms

- **Clinical trial** — a multi-year study to prove a drug is safe and effective, run in phases (Phase 1 → 4). Tracked because rivals must run them publicly.
- **NCT ID** — the unique identifier ClinicalTrials.gov gives every trial (e.g. `NCT05305677`). The platform's primary key for a trial.
- **ClinicalTrials.gov (CT.gov) v2 API** — the U.S. National Institutes of Health's official JSON interface for trial data. Fast, never bot-blocked, and the platform's primary trial source.
- **CTIS / ICTRP** — the EU's Clinical Trials Information System and the WHO's International Clinical Trials Registry Platform — secondary registries used for coverage breadth, linked back to CT.gov only by exact NCT match.
- **Snapshot / version** — a dated "photograph" of a trial's key fields at one CT.gov record version, stored in `trial_versions`.
- **Diff** — the field-by-field comparison of two snapshots that finds what changed.
- **Materiality (0-100)** — a transparent, rules-based score of how big a change is competitively. A termination scores 95; an eligibility tweak scores ~42. The UI treats ≥50 as "material."
- **"So-what"** — the one-sentence plain-English interpretation attached to each change (e.g. "Readout delayed; timing window opens").
- **Direction** — `up/down`, `slip/accel`, `add/remove`, `flip`, `none` — the shape of the change, used for the up/down arrow icons.
- **Investigator / KOL** — the lead doctor running a trial (an "overall official" or principal investigator). KOL = key opinion leader.
- **Degree centrality (0..1)** — how connected an investigator is in the co-investigator network: distinct people they've shared a trial with, divided by (N-1).
- **Screening engine** — the one query engine that powers every "screener": a validated filter compiled to safe SQL.
- **PQL (Pharma Query Language)** — a one-line text query (e.g. `trials phase>=2 and indication=MASH sort primary_completion_date asc`) that compiles into the screening engine's request. It is an *interface over* the engine, not a parallel query path.
- **Monitor** — a saved screen that re-runs on a cadence and alerts on changes (entries/exits/status flips).
- **Catalyst** — a dated forward-looking competitive event (a trial readout, an FDA advisory-committee meeting, a regulatory decision).
- **`competes_with`** — an inferred knowledge-graph edge marking two assets as competitors (shared indication + same mechanism + comparable phase).

## How it connects to the rest of the platform

**Feeds in (sources):** The trio of registries — CT.gov v2 (primary), CTIS, ICTRP — plus the FDA Advisory Committee calendar. CT.gov is also reachable from the **news/feed ingestion subsystem**: a bookmarked `clinicaltrials.gov/search?term=...` URL is detected by the crawler and routed to [crawler/clinicaltrials.py](pharma_ci/crawler/clinicaltrials.py), turning a static bookmark into a "new trial activity" monitor whose results flow through the normal dedup → filter → enrich → feed pipeline.

**Feeds out (consumers):**
- The **what-changed feed / alert bell**: terminal trial flips inside a monitored screen emit a `Signal` ([monitors.py](pharma_ci/app/monitors.py)); the **alert-rules engine** (hourly sweep) and the **daily digest** roll these into alerts.
- The **knowledge graph**: `build_trial_graph` links trials to companies/assets/people and `infer_competes_with` derives competitor edges ([trial_graph.py](pharma_ci/app/trial_graph.py)), feeding the entity-resolution and graph subsystems.
- The **forecast subsystem**: `/trials/{nct}/forecast` ([trial_page.py](pharma_ci/app/api/trial_page.py)) reads the landscape + history to produce an explainable probability-of-success.
- The **catalyst calendar**: the landscape sync emits trial-readout catalysts and the FDA AdComm task emits authoritative regulatory catalysts.
- **Entitlements / multi-tenancy**: every read path (trial page, investigator page, screen) is scoped to the caller's visible indications via `scope_trials` / the gateway `SCOPE_RULES`.

## Current state, gotchas & risks

- **The `term=` vs `cond=` false-match fix is the headline gotcha.** CT.gov's `query.term=` searches *all* trial text — including the eligibility criteria. A bookmark searching for, say, an asset could match trials that merely *exclude* that asset in their eligibility section ("patients must not have taken X"), producing false matches. The fix: the landscape ingest uses **`query.cond=`** (condition-only) — see [clinicaltrials_landscape.py](pharma_ci/app/clinicaltrials_landscape.py) line 196. The bookmark connector still maps the bookmark's own params (`term`→`query.term`, `cond`→`query.cond`) faithfully ([crawler/clinicaltrials.py](pharma_ci/crawler/clinicaltrials.py)), so bookmarks that were saved with `term=` inherit the broad-match behaviour — keep new trial bookmarks on `cond=` where possible.

- **Deep diff only covers the last two versions.** `record_changes_for_trial` diffs the latest pair of full version documents for non-status fields (enrollment, dates, sites, endpoints) — see [trial_history.py](pharma_ci/app/trial_history.py) lines 179-201. Status transitions are detected across the *whole* history (cheap), but if a trial changed enrollment two versions ago and the detector hadn't run yet, that older enrollment change can be missed. Mitigation: there is a `backfill_trial_changes.py` script and a change-backfill queue. The daily cadence keeps the gap small in practice.

- **Detector is throttled and best-effort.** `detect_trial_changes` runs over only the **80 most-recently-synced trials** by default, sleeping 0.3s between trials to be polite to CT.gov ([intelligence_tasks.py](pharma_ci/workers/intelligence_tasks.py)). A trial outside that window on a given night waits for its turn. CT.gov uses the **internal** `/api/int/` history endpoint — undocumented and could change shape; failures degrade per-trial with a logged warning, not a crash.

- **ICTRP is effectively a no-op today.** The WHO public search surface is access-gated (probed 2026-06): `/api/*` 404s and the search endpoints redirect to a "NoAccess" page. The adapter cleanly degrades to `[]` until WHO crawl credentials or a reachable XML mirror are configured via the `ICTRP_SEARCH_URL` env var. So EU/WHO coverage is real for **CTIS** but mostly absent for **ICTRP** right now.

- **Registries are conservative by design.** A CTIS/ICTRP record is only linked to a trial on an **exact NCT match** in its secondary IDs — never by title similarity — and registry-only records are **never written to `landscape_trials`**, so they can't inflate a landscape or screener count ([registry_tasks.py](pharma_ci/workers/registry_tasks.py)). The trade-off: many EU trials with no NCT cross-ref stay invisible on the trial page.

- **FDA AdComm scraping is fragile-by-nature.** fda.gov sits behind Akamai bot detection and renders the calendar client-side, so the task is forced through the stealth-browser fetcher. The parse is a tolerant BeautifulSoup walk; a site redesign degrades the task to `{ok: False}` rather than crashing the beat, but could silently stop producing AdComm catalysts.

- **Investigator profiles are CT.gov-PI-only.** By product decision there is no publications gate — the projection is built purely from CT.gov overall officials. Name normalization (`name_norm`) is the dedup key; two spellings of the same person that normalize differently will appear as two KOLs. Centrality is a simple MVP degree metric, not a weighted influence score.

- **Materiality and the "so-what" are hand-tuned rules.** The base weights and score thresholds in [trial_diff.py](pharma_ci/app/trial_diff.py) (`_FIELD_BASE`, the `grade` branches) are editorial judgements, not learned. They are transparent and easy to defend, but tuning them is a manual exercise.

- **Solid bits:** the diff/grade functions are pure and unit-tested; PQL ships with a built-in self-test (`python -m app.pql`) covering ~30 cases; all screen filters are parameterized and schema-validated (no injection, no arbitrary column access); change writes are idempotent.

## What to know for the tech meeting

- **"We snapshot every tracked trial and diff it over time."** The unit of value is a `trial_changes` row: a graded change with a plain-English so-what and version provenance. Materiality ≥50 = material.
- **"Our trial source is the CT.gov v2 API, not scraping."** It's the official JSON endpoint — fast, never bot-blocked. EU/WHO registries add coverage; FDA AdComm adds the regulatory calendar.
- **"The `term=` → `cond=` fix matters."** Be ready to explain that CT.gov's broad `term=` search reads eligibility text and caused false matches; the landscape ingest now uses condition-only `cond=`.
- **"PQL is sugar over one screening engine."** One engine, two entities (trial, investigator); PQL and the visual builder both compile to the same validated, parameterized request. A saved screen becomes a monitor.
- **"Monitors funnel into the one alert pipeline."** A terminal flip in a watched screen emits a `Signal` into the same bell as everything else — no parallel alert system.
- **Likely question — "How do you avoid missing changes?"** Honest answer: status transitions are detected over the full history; non-status fields only over the last two versions, with a daily detector capped at 80 trials and a backfill queue for catch-up.
- **Likely question — "Is ICTRP live?"** No — it's access-gated and degrades to empty; CTIS works. Be candid.
- **Likely question — "Is the history endpoint stable?"** We use CT.gov's internal `/api/int/` history route; it's undocumented, so it's a watch item, but failures are isolated per-trial.
- **Likely question — "How is materiality computed — is it AI?"** No, it's transparent rules (field weights + status/enrollment/date branches), deliberately not a black box, so the score is explainable to a customer.
- **Likely question — "Can a registry record inflate our trial counts?"** No — registries link only on exact NCT and never write to the landscape table.

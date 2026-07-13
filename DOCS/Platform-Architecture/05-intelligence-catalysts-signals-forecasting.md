# Intelligence: Catalysts, Events, Signals, Forecasting & Graph
> As of 2026-06-18. Part of the PharmaPulse CI Platform Architecture handbook.

## In one paragraph (plain English)
This is the "so what?" brain of the platform. Everything else (the crawlers, the
article feed, the clinical-trial pull) gathers raw facts; this layer turns those
facts into **forward-looking competitive intelligence** — a calendar of upcoming
events that can move a drug program or a stock (we call them **catalysts**), a
"what just changed" alert stream (**signals**), a probability forecast of whether
a drug will succeed (**forecasting**), and a map of how every drug, company,
trial and event connects (the **knowledge graph**). In short: it answers "what is
about to happen, how big is it, how likely is it, and who does it affect?"

## Why it exists
A competitive-intelligence (CI) analyst at a pharma company does not get paid to
read the news — they get paid to tell leadership *what it means for us and what
happens next*. The problem this layer solves is the gap between **raw data**
(thousands of trials and articles) and a **decision-ready view**: which rival is
about to report Phase 3 data next month, whether that data is likely to be
positive, and what it does to our own program if it is. Doing that by hand across
a whole therapy area is slow and never complete. This subsystem does it
continuously and shows its work (every number is sourced or labelled as an
estimate), so an analyst can trust it in front of a director.

## How it works, step by step

The layer is built in stages, each consuming the previous one:

```
 CT.gov trials ┐
 news articles ┼─► [1] LANDSCAPE  ──► landscape_trials  (one row per trial)
 (corpus)      ┘                       │
                                       ▼
        [2] CATALYSTS  ── trial readouts (from CT.gov dates)
                         + PDUFA/conference/earnings (LLM-extracted from news)
                         + confirmed FDA dates (curated / AdComm scrape)
                                       │
              ┌────────────────────────┼───────────────────────────┐
              ▼                        ▼                           ▼
      [3] IMPACT SCORING       [4] KNOWLEDGE GRAPH         [5] SIGNALS
      (how big? who else?)     (who connects to whom)      (what changed?)
              │                        │                           │
              └──────────┬─────────────┘                           │
                         ▼                                         ▼
                 [6] FORECASTING (predict.py)              the bell / "what changed" feed
                 base rate + trained model + LLM
                         │
                         ▼
                 [7] FORESIGHT  (ask-anything: forecast / scenario / narrative)
                 [8] POSITION WATCH (threats to MY assets)
                 [9] TRACK RECORD (grades its own past forecasts)
```

1. **Landscape sync.** [clinicaltrials_landscape.py](pharma_ci/app/clinicaltrials_landscape.py)
   reads the free ClinicalTrials.gov (CT.gov) v2 API for each tracked indication
   (e.g. MASH, AUD, ALD) and upserts one `LandscapeTrial` row per study — asset
   (drug), sponsor (company), phase, status, dates. The function `sync_indication`
   does this; `sync_all` does every indication then runs the "global-once" passes
   (`run_global_passes`).

2. **Catalyst extraction.** Two sources:
   - From CT.gov: a trial's future *primary-completion date* becomes a
     `trial_readout` catalyst (`_readout_catalyst_from_trial`).
   - From the news corpus: [catalyst_extract.py](pharma_ci/app/catalyst_extract.py)
     `extract_corpus_catalysts` scans recent high/medium-priority articles and
     asks an LLM (large language model) to pull out FUTURE dated events — a PDUFA
     (the FDA's "Prescription Drug User Fee Act" decision deadline), a conference
     presentation, guided "data expected Q3 2026", an earnings date.
   - Confirmed regulatory dates (FDA Advisory Committee meetings, hand-keyed PDUFAs)
     enter via [catalyst_precedence.py](pharma_ci/app/catalyst_precedence.py),
     which *overrides* the lower-confidence guesses (precedence: `fda > ct_gov > corpus_llm`).

3. **Impact scoring.** [catalyst_impact.py](pharma_ci/app/catalyst_impact.py)
   `compute_impact` gives each catalyst a 0–100 **magnitude** using a transparent
   rule (catalyst type × trial phase × date confidence — no LLM), a **severity
   tier** (high/medium/low), the **affected assets** (rivals it reads through to,
   pulled from the knowledge graph), and a one-line **so-what**.

4. **Knowledge graph build.** [graph/build.py](pharma_ci/app/graph/build.py)
   assembles a graph of nodes (trial, asset, company, mechanism, indication,
   catalyst, person) and edges (`develops`, `competes_with`, `studies`,
   `read_out`…) entirely from the structured data already in the database. Stored
   in Postgres tables `kg_nodes` / `kg_edges` via [graph/store.py](pharma_ci/app/graph/store.py).

5. **Signal detection.** [signals.py](pharma_ci/app/signals.py) `run_detectors`
   diffs recent activity to surface *changes*: new entrants, coverage spikes,
   high-priority events, halted trials. Each becomes a `Signal` row that feeds the
   notification bell.

6. **Forecasting.** [prediction.py](pharma_ci/app/prediction.py) `predict` fuses
   three grounded inputs — a historical **base rate** (reference class), an in-house
   **trained model**, and **recent news evidence** — and asks a calibrated LLM for a
   final probability + drivers, then mathematically pulls the LLM's number back
   toward the statistical anchor.

7. **Foresight.** [foresight.py](pharma_ci/app/foresight.py) `ask` is the
   "ask anything" front door: it routes a free-text question to a forecast, a
   "what if" scenario, or an archive narrative.

8. **Position watch.** Same file + [app/api/position_watch.py](pharma_ci/app/api/position_watch.py)
   answers "what threatens us?" — upcoming rival catalysts ranked by how much they
   could shift one of *your* assets' competitive position.

9. **Track record.** [forecast/track_record.py](pharma_ci/app/forecast/track_record.py)
   logs every forecast and later grades it against the real outcome (Brier score),
   so the system's accuracy is measured in the open.

All of this runs on a schedule via [workers/intelligence_tasks.py](pharma_ci/workers/intelligence_tasks.py)
(beat times below) and is also triggerable on demand from admin API endpoints.

## What is statistically modeled vs. LLM-estimated vs. heuristic (read this carefully)

This is the single most important thing to be honest about. The layer mixes three
very different kinds of "intelligence", and the founder should be able to say which
is which:

| Output | What kind of math is behind it | Honest label |
| --- | --- | --- |
| **Catalyst magnitude / severity** | Pure rule: `base(type) × phase_mult × confidence_mult`. No LLM, no learning. | **Heuristic** (transparent, auditable) |
| **Catalyst dates from news** (PDUFA, conferences) | An LLM reads the article and extracts the date. | **LLM-estimated** (confidence stored as 0.6) |
| **Catalyst dates from CT.gov** | Pulled straight from the trial registry. | **Authoritative data** (0.95 if ACTUAL) |
| **Base rate / reference class** | Real published phase-transition success rates (BIO/Biomedtracker, Wong-Siah-Lo 2019) × therapy-area multipliers. | **Literature statistics** (cited) |
| **Reference-class match** (refclass.py) | Real Wilson-interval proportion over the platform's own resolved trials. | **Statistics on our own data** |
| **Trained outcome model** | A genuine logistic-regression ML model (numpy), trained on trial-advancement data. Optional PyTorch MLP backend exists. | **Trained ML** (real, but small data) |
| **Final forecast probability** | LLM reasons to a number, then it is **regularised toward** the base-rate+model anchor (keep 70%) and clamped. | **LLM + statistical correction** |
| **Forecast drivers / rationale / scenarios** | LLM prose, grounded in cited sources. | **LLM-estimated** |
| **Class read-through, biology backdrop** | Heuristic proportion / external genetics database (Open Targets). | **Heuristic + external data** |

So: **there IS a real trained ML model** (`LogisticOutcomeModel` in
[forecast/model.py](pharma_ci/app/forecast/model.py)), and **there IS a real
PyTorch path** ([forecast/torch_model.py](pharma_ci/app/forecast/torch_model.py)) —
but the headline forecast probability the user sees is primarily an **LLM estimate
that is mathematically anchored** to those statistical signals, not the raw output
of the ML model. The ML model and the base rate together form the "anchor" the LLM
is pulled toward.

## How forecasting actually works (the heart of the chapter)

`predict()` in [prediction.py](pharma_ci/app/prediction.py) is the centerpiece.
For a chosen subject (a drug, company or trial):

1. **Resolve the subject** (`_resolve_subject`) — look it up in `landscape_trials`
   to find its phase, mechanism, indication, sponsor, enrollment.
2. **Base rate** ([forecast/priors.py](pharma_ci/app/forecast/priors.py)
   `reference_class`) — the historical probability a drug at this phase, in this
   therapy area, with/without a selection biomarker, eventually gets approved. This
   is the "Likelihood of Approval (LOA)" computed by multiplying published
   phase-transition rates (e.g. Phase 1→2 = 52%, Phase 2→3 = 28.9%) and applying
   therapy-area multipliers (oncology ~0.67×, hematology ~3.02× vs the 7.9%
   all-indication benchmark). Every number cites BIO/Biomedtracker and Wong-Siah-Lo.
3. **Trained model** ([forecast/model.py](pharma_ci/app/forecast/model.py)) — the
   logistic-regression model's probability for the same subject. The model was
   trained on the platform's own trials plus a broad CT.gov sample, with the label
   = "the program advanced past its phase (1) vs the trial was terminated (0)".
4. **Anchor** = the mean of whichever of (base rate, model) are available.
5. **Evidence** (`_retrieve_evidence`) — recent news articles about the subject,
   scored by priority and recency, formatted as numbered sources `[1] [2]…` so the
   LLM can cite them.
6. **Graph context** (`_graph_context`) — same-mechanism competitors and upcoming
   catalysts for this asset, from the knowledge graph.
7. **Biology backdrop** (`forecast/biology.py`, optional) — top genetically-associated
   targets for the disease from Open Targets (a free public genetics database).
8. **Class read-through** ([forecast/readthrough.py](pharma_ci/app/forecast/readthrough.py)) —
   among same-mechanism siblings, what share advanced vs failed.
9. **The LLM** reasons to a final probability + drivers (each cited) + "what would
   change my mind" + leading indicators + so-what.
10. **Calibration** (`_calibrate`) — LLMs are overconfident, so the system keeps
    only 70% of the LLM's deviation from the anchor (`_CALIBRATION_KEEP = 0.7`) and
    clamps the result to 1%–99%.
11. **Confidence band** ([forecast/bands.py](pharma_ci/app/forecast/bands.py)) — an
    honest +/- interval built from three uncertainty sources (thin data, the
    signals disagreeing, and measured miscalibration) combined in quadrature.
12. **Grounded or silent** — if there is *neither* a base rate *nor* any news
    evidence, it returns `insufficient_signal` and refuses to invent a number.

Every served forecast is then logged to the ledger (`persist_prediction`) so it can
be graded later.

## Key components & files

### Catalysts
| Component | What it does | Where it lives (file) |
| --- | --- | --- |
| `extract_corpus_catalysts` | LLM-extracts future dated events from recent news; global cap of 120 articles/day (cost stays flat as indications scale) | [catalyst_extract.py](pharma_ci/app/catalyst_extract.py) |
| `compute_impact` / `recompute_all` | Rule-based 0–100 magnitude, severity tier, affected rivals, so-what | [catalyst_impact.py](pharma_ci/app/catalyst_impact.py) |
| `competing_neighbors` | The asset's live `competes_with` neighbors in the graph (the read-through set) | [catalyst_impact.py](pharma_ci/app/catalyst_impact.py) |
| `apply_authoritative` / `supersede_lower_rank` | Confirmed FDA dates that override CT.gov/LLM guesses (source precedence) | [catalyst_precedence.py](pharma_ci/app/catalyst_precedence.py) |
| `derive_window` / `lifecycle_status` | Turn an imprecise date ("Q3 2026") into an honest band; roll status scheduled→occurred→slipped | [catalyst_windows.py](pharma_ci/app/catalyst_windows.py) |
| Catalyst calendar API + `.ics` export | List/filter catalysts; downloadable & subscribable calendar feed | [app/api/catalysts.py](pharma_ci/app/api/catalysts.py) |

### Events & Signals
| Component | What it does | Where it lives (file) |
| --- | --- | --- |
| `run_detectors` | New-entrant, volume-spike, high-impact, halted-trial detectors → `Signal` rows | [signals.py](pharma_ci/app/signals.py) |
| Signals API | Ranked "what changed" feed; `POST /signals/detect` | [app/api/signals.py](pharma_ci/app/api/signals.py) |
| `build_event_history` | Aggregates signals + past catalysts + material trial changes into one `CuratedEvent` timeline; preserves analyst validation | [events.py](pharma_ci/app/events.py) |
| `validate_event` / `resolve_prediction_manual` | Analyst-in-the-loop confirm/correct/flag; manual forecast resolution | [events.py](pharma_ci/app/events.py) |

### Forecasting / ML
| Component | What it does | Where it lives (file) |
| --- | --- | --- |
| `predict` | The grounded, calibrated forecast engine (the core) | [prediction.py](pharma_ci/app/prediction.py) |
| `reference_class` / `seed_priors` | Literature base rates + therapy-area multipliers + observed overlay | [forecast/priors.py](pharma_ci/app/forecast/priors.py) |
| `match` | Tightest adequately-sized historical cohort + Wilson interval | [forecast/refclass.py](pharma_ci/app/forecast/refclass.py) |
| `LogisticOutcomeModel` | Real trained ML (numpy logistic regression) + per-feature attributions | [forecast/model.py](pharma_ci/app/forecast/model.py) |
| `TorchOutcomeModel` | Optional PyTorch MLP backend behind the same seam (only if torch installed + trained) | [forecast/torch_model.py](pharma_ci/app/forecast/torch_model.py) |
| `confidence_band` | Honest +/- interval from sampling + ensemble + calibration uncertainty | [forecast/bands.py](pharma_ci/app/forecast/bands.py) |
| `disease_biology` | Open Targets genetic-evidence backdrop (best-effort, free) | [forecast/biology.py](pharma_ci/app/forecast/biology.py) |
| `class_readthrough` | Class-conditioned prior from same-mechanism siblings | [forecast/readthrough.py](pharma_ci/app/forecast/readthrough.py) |
| `backtest` / `scorecard` / `persist_prediction` / `resolve_pending` | The self-grading calibration loop (Brier, skill, reliability diagram) | [forecast/track_record.py](pharma_ci/app/forecast/track_record.py) |
| `sync_historical` | Pull a broad CT.gov sample into `historical_trials` for training | [forecast/aact.py](pharma_ci/app/forecast/aact.py) |
| Forecast/predict APIs | `/forecast/priors`, `/predict`, `/forecast/train`, `/forecast/track-record`, `/forecast/backtest` | [app/api/forecast.py](pharma_ci/app/api/forecast.py), [app/api/predict.py](pharma_ci/app/api/predict.py) |

### Foresight, Graph, Monitors, Landscape
| Component | What it does | Where it lives (file) |
| --- | --- | --- |
| `ask` / `scenario` / `position` / `scan_threats` | Ask-anything router, "what if" scenarios, position vs rivals, threat scan | [foresight.py](pharma_ci/app/foresight.py) |
| `build_graph` | Full rebuild of the knowledge graph from landscape + catalysts + investigators | [graph/build.py](pharma_ci/app/graph/build.py) |
| `PostgresTableStore` | Graph stored as `kg_nodes`/`kg_edges` in Postgres; neighborhood traversal; bi-temporal "as of" | [graph/store.py](pharma_ci/app/graph/store.py) |
| Graph API | `/graph/stats`, `/graph/search`, `/graph/entity`, `/graph/rebuild` | [app/api/graph.py](pharma_ci/app/api/graph.py) |
| `evaluate` | Re-run a saved screen, diff vs last snapshot, emit added/removed/field-change events + halt signals | [monitors.py](pharma_ci/app/monitors.py) |
| Monitors API | Saved screens + user monitors (create/run-now/pause/delete) | [app/api/monitors.py](pharma_ci/app/api/monitors.py) |
| Position-watch API | `GET /position-watch?days=90` — threats to my assets, scored | [app/api/position_watch.py](pharma_ci/app/api/position_watch.py) |
| Landscape ingestion | CT.gov → `landscape_trials` + readout catalysts + status history | [clinicaltrials_landscape.py](pharma_ci/app/clinicaltrials_landscape.py) |
| Landscape API | Asset table, phase×mechanism matrix, whitespace, trending, KOLs | [app/api/landscape.py](pharma_ci/app/api/landscape.py) |

### Frontend (the Intelligence workspace)
| Component | What it does | Where it lives (file) |
| --- | --- | --- |
| `IntelligenceApp` | The shell: indication filter + 12 sub-views grouped (Landscape / Calendar / Sentinels / Analysis) | [intelligence/IntelligenceApp.tsx](src/intelligence/IntelligenceApp.tsx) |
| `CatalystCalendar` | The catalyst calendar UI | [intelligence/CatalystCalendar.tsx](src/intelligence/CatalystCalendar.tsx) |
| `ForecastPanel` | Run a forecast on an asset; shows probability, band, drivers, base rate | [intelligence/ForecastPanel.tsx](src/intelligence/ForecastPanel.tsx) |
| `ForesightView` | Ask-anything box (forecast / scenario / narrative) | [intelligence/ForesightView.tsx](src/intelligence/ForesightView.tsx) |
| `GraphExplorer` | Visual neighborhood explorer over the knowledge graph | [intelligence/GraphExplorer.tsx](src/intelligence/GraphExplorer.tsx) |
| `SoWhatPanel` | Grounded one-click brief for an indication | [intelligence/SoWhatPanel.tsx](src/intelligence/SoWhatPanel.tsx) |
| `MonitorsView` | Create/manage saved monitors | [intelligence/MonitorsView.tsx](src/intelligence/MonitorsView.tsx) |

## Scheduled jobs (real beat times, from [workers/celery_app.py](pharma_ci/workers/celery_app.py))

All times are **UTC**. Celery "beat" is the scheduler; these tasks live in
[workers/intelligence_tasks.py](pharma_ci/workers/intelligence_tasks.py).

| Task | When | What it does |
| --- | --- | --- |
| `sync_landscape` | daily **04:40** | Pull CT.gov trials → `landscape_trials` + readout catalysts, then global-once passes (entity resolution, trial graph, **catalyst impact recompute**, investigator profiles) |
| `refresh_catalysts` | daily **05:10** | LLM-extract dated catalysts from recent news |
| `detect_trial_changes` | daily **05:40** | Pull CT.gov record history for tracked trials → graded changes |
| `detect_signals` | every **6h at :50** | Run the change detectors → signals |
| `position_watch` | daily **06:10** | Emit threat signals for upcoming rival catalysts vs My Assets |
| `evaluate_due_monitors` | hourly **:15** | Re-run user monitors due this cycle |
| `sync_fda_adcomm` | weekly **Mon 05:55** | Scrape the FDA AdComm calendar → confirmed `adcomm` catalysts |
| `resolve_forecast_outcomes` | weekly **Mon 06:40** | Grade pending forecasts against fresh trial statuses (Brier) |
| `dispatch_sync_backfill` | hourly **:05** | Catch up any indication whose sync fell >2× behind (only when `use_sync_chord` flag on) |

Ordering matters: catalyst refresh (05:10) runs before the AdComm scrape (Mon
05:55) so freshly-guessed dates get superseded by confirmed ones the same morning;
forecast resolution (Mon 06:40) runs after the landscape (04:40) and trial-change
(05:40) jobs so it grades against the freshest statuses.

## Key concepts & terms

- **Catalyst** — an upcoming dated event that can move a drug program or stock:
  a trial readout, a PDUFA (FDA decision deadline), an AdComm (FDA Advisory
  Committee meeting), a conference data presentation, an earnings call.
- **PDUFA** — Prescription Drug User Fee Act; in practice "the date by which the
  FDA must decide on a drug". The highest-magnitude catalyst type (base 80/100).
- **Readout** — when a trial reports its results. Derived from CT.gov's
  primary-completion date.
- **Magnitude / severity** — the rule-based 0–100 importance score and its
  high/medium/low tier. Auditable, no LLM.
- **Read-through** — how an event about one drug affects *other* drugs (its
  `competes_with` neighbors). "Rival reports good data → bad read-through for us."
- **Base rate / reference class / LOA** — the historical probability of success for
  a drug "like this one" (phase × therapy area × mechanism). LOA = Likelihood of
  Approval. The forecast's anchor.
- **Brier score** — a forecasting accuracy measure: mean of (predicted probability −
  actual outcome)². Lower is better. **Skill** = 1 − Brier/baseline.
- **Calibration** — whether "70% confident" predictions actually come true ~70% of
  the time. The system measures its own calibration gap and widens bands accordingly.
- **Signal** — a detected *change* (new entrant, coverage spike, halted trial) that
  surfaces in the notification bell.
- **Knowledge graph** — a network of nodes (assets, companies, trials, mechanisms,
  catalysts, people) and typed edges. Stored in Postgres; supports "as of a date"
  queries (bi-temporal).
- **Reference-class back-off** — when a precise cohort (phase × mechanism × disease)
  is too small, drop one dimension at a time until you have ≥15 trials, so the rate
  is meaningful (`MIN_N = 15`).
- **MoA / moa_class** — Mechanism of Action; how a drug works (e.g. "THR-β agonist").
- **Grounded or silent** — the platform-wide rule: never produce a number or claim
  without a citation or a base rate; otherwise return "insufficient signal".

## How it connects to the rest of the platform

**Feeds INTO this layer:**
- The **ingestion / scraping** subsystem produces `Article` rows; the **enrichment**
  subsystem produces `ArticleAIAnalysis` (priority, indications, summary) and
  `ArticleEntity` (extracted companies/drugs). Catalyst extraction, signal
  detection, and forecast evidence all read these.
- **ClinicalTrials.gov** is the structured backbone for `landscape_trials`,
  readout catalysts, the training data, and the graph.
- The **entity resolution / alias** system canonicalizes company and asset names so
  "Madrigal Pharmaceuticals, Inc." and a corpus mention map to one identity.

**This layer feeds INTO:**
- The **notification bell / alerts** — signals, monitor hits, and position-watch
  threats all become `Signal` rows the alert engine consumes.
- The **RAG / archive Q&A** — Foresight's narrative branch reuses `app.rag`.
- **Watchlists / "My Assets"** — position watch reads the user's saved assets to
  compute personalized threats.
- The **synthesis / battlecards / digests** — the landscape, catalysts and graph
  are the structured spine those briefs are built on.
- The **calendar (.ics)** — users subscribe their Google/Outlook/Apple calendar to
  the catalyst feed.

## Current state, gotchas & risks

**What's solid:**
- Catalyst magnitude and impact are fully transparent rules — no black box, every
  factor is exposed in `components` for audit.
- Source precedence is real and disciplined: a confirmed FDA date supersedes (but
  never deletes) the CT.gov/LLM guesses, and slips ≥14 days are tracked.
- The forecast engine genuinely refuses to answer when ungrounded
  (`insufficient_signal`), and the LLM number is mathematically reined in toward
  statistical anchors. The track-record loop is honest and self-grading.
- Defensive coding throughout: missing graph/resolution tables yield empty results,
  not crashes (`competing_neighbors`, `run_global_passes` wrap everything in
  try/except + rollback so a sync never breaks).

**Fragile / half-built / honest caveats:**
- **The trained ML model is real but small-data.** `LogisticOutcomeModel.train`
  requires ≥30 labelled two-class rows or it refuses. With only a few hundred
  tracked trials plus the optional `historical_trials` sample, it can be noisy.
  The code itself notes logistic is the default *because at this data volume it's
  better-calibrated than the MLP*. The PyTorch backend exists and is wired
  (`active_backend`), but is opt-in and only used if torch is installed AND trained.
- **The headline probability is mostly LLM.** Be precise: it is an LLM estimate
  *anchored* to the base rate + model (keep 70%), not the raw ML output. The
  drivers and rationale are entirely LLM prose (grounded, but prose).
- **Backtest outcome ≠ endpoint success.** The self-grading loop scores "did the
  program advance a phase vs get terminated", because CT.gov status does **not**
  capture whether a trial *hit its endpoint*. This is stated as a known limitation
  in `scorecard`'s `outcome_definition` and surfaced in the UI.
- **LLM catalyst dates carry confidence 0.6** and are only as good as the article.
  A vague "data expected H2 2026" becomes a wide window, not a fake day — good — but
  it's still an estimate until an authoritative date supersedes it.
- **Graph is a full rebuild, not incremental.** `build_graph` clears and re-inserts
  every run. Fine at current scale; the code flags incremental updates as "a later
  refinement". `competes_with` is bounded (≤10 per MoA group, ≤12 market leaders)
  to avoid fully connecting huge groups.
- **New-entrant detection self-suppresses on thin history** (skips if <15 prior
  entities) so a fresh backfill doesn't flag everything as "new" — correct, but it
  means right after onboarding a new indication, some signals stay quiet.
- **External dependencies degrade silently:** Open Targets biology and the AdComm
  scrape both fall back to None/`{ok: false}` on failure. Good for resilience, but
  it means a forecast can quietly lose its biology backdrop with no loud error.
- **Cost control is deliberate:** corpus catalyst extraction is a *global* daily cap
  (120 articles), explicitly NOT per-indication, so LLM cost stays flat as
  indications scale. Don't let anyone "improve" it into a per-indication loop.

## What to know for the tech meeting

- **One-liner to open with:** "This layer turns trials and articles into a catalyst
  calendar, a what-changed feed, and grounded probability forecasts — and it grades
  its own forecasts in the open."
- **Be precise about the ML question.** "Yes, there's a real trained model — a
  logistic regression in numpy, plus an optional PyTorch MLP — but the forecast the
  user sees is an LLM estimate *mathematically anchored* to that model and to
  published base rates. We keep 70% of the LLM's deviation and clamp it." This is the
  single most likely question and the most common place to overclaim.
- **Magnitude is a rule, not AI.** If asked "how do you score importance?": catalyst
  type × phase × date confidence, 0–100, every factor exposed. No LLM in that loop.
- **Grounded or silent is the safety rail.** No base rate and no evidence → it
  returns "insufficient signal" rather than inventing a number.
- **We measure our own accuracy.** Brier score, skill vs a naive baseline, and a
  reliability diagram — bootstrapped now via a backtest on resolved trials and
  accruing real outcomes weekly.
- **Honest limitation to volunteer first:** "Our backtest scores advancement, not
  endpoint success — CT.gov status doesn't tell us if a trial actually worked." Saying
  this unprompted builds credibility.
- **Likely tech questions & one-line orientation:**
  - *"Where's the graph stored / is it Neo4j?"* — In Postgres (`kg_nodes`/`kg_edges`)
    behind a `GraphStore` interface; we can swap to Apache AGE or Neo4j with zero
    caller changes.
  - *"How fresh is the data?"* — CT.gov daily 04:40, catalysts 05:10, signals every
    6h; staleness >30 days is flagged in the UI.
  - *"How do you stop LLM cost exploding as indications grow?"* — Catalyst extraction
    is a fixed global daily cap (120 articles), not per-indication.
  - *"What's the real training set size?"* — A few hundred tracked trials plus an
    optional broad CT.gov sample (`historical_trials`); the model refuses to train
    on <30 labelled rows. This is the honest scaling limit.
  - *"How do you handle conflicting catalyst dates?"* — Source precedence: confirmed
    FDA > CT.gov registry > LLM-from-news; lower ranks are superseded, never deleted.

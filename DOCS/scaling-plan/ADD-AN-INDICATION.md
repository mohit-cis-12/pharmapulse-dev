# Adding a New Indication — Operator Guide

This is the end-to-end guide for onboarding a new therapy area (indication) onto the platform. It
reflects the engine as built (P1–P5). Worked example used throughout: **PBC (Primary Biliary
Cholangitis)**, onboarded live on staging.

---

## 1. The mental model

An "indication" is a single registry row in `therapy_areas` (keyed by a short `key` like `MASH`, `PBC`)
plus the config + content that hangs off it. Adding one means **registering** it, **configuring** it
(what to watch), and **activating** it (which backfills its data and lights it up across every surface).
No code change and no deploy — the whole system is registry-driven.

A registered + active indication automatically appears in:

| Surface | Driven by |
|---|---|
| Config / screener facet / dashboard grouping | `therapy_areas` (the registry) |
| News feed + relevance tagging | `keyword_terms` + `keyword_rules` (the "what's relevant" config) |
| Clinical-trial landscape + readout catalysts | the CT.gov **query** → `landscape_trials` → `trial_indications` |
| Competitor framing | `feed_competition_groups` |
| Disease-class inference + ontology rollup (A6/B6) | `therapy_areas.ontology_term_id` → the MONDO DAG |
| Config template class (P3) | `therapy_areas.config_template_key` (defaults to `ci-default`) |
| Scheduling cadence (P4) | `therapy_areas.activity_tier` (`hot`/`standard`/`longtail`/`paused`) |

The lifecycle of the onboarding itself is a state machine in [app/onboarding.py](pharma_ci/app/onboarding.py):
`draft → activating → backfilling → live` (with `failed` recoverable, and a separate `status` axis of
`active`/`deprecated` for retirement).

---

## 2. The fastest path — the Onboarding Wizard (UI)

The headline experience: **type a disease name, review what the AI drafts, approve, activate.** The whole
indication control plane lives under **Admin settings** — click your **avatar (top-right) → Team & Access**,
then the **Indications** tab. Its sub-tabs are **Onboard indication** (the wizard), **Manage indications**
(edit / lifecycle / re-sync / purge — §7), **Config templates**, and **Scheduling health**. To add one,
open **Onboard indication** (the React wizard,
[src/onboarding/OnboardingWizard.tsx](src/onboarding/OnboardingWizard.tsx)). The stepper is:

1. **Name it** — enter the key (e.g. `PBC`) and label (`Primary Biliary Cholangitis`). Creates the
   registry row as a `draft` (disabled — nothing is live yet).
2. **Generate drafts** — the wizard calls the generators (now backed by **DeepSeek**):
   - **AI config** (B2) → synonyms, keyword rules, candidate competitors.
   - **CT.gov query** (B4) → a Boolean OR query over the synonyms.
   - **Competition groups** (B1) → data-driven from any landscape sponsors already seen.
3. **Review & approve** — nothing is live until you approve each draft. Approving **promotes** the draft
   into the live config tables.
4. **Activate** — flips `draft → backfilling`, enables the feed, sets the CT.gov query, and enqueues the
   immediate landscape backfill. When the backfill finishes it goes `→ live`.

Each wizard button maps 1:1 to an API endpoint (next section), so anything the UI does you can also
script.

---

## 3. The API / CLI steps (what the wizard calls)

All endpoints are admin-gated. Routes live in [app/api/onboarding.py](pharma_ci/app/api/onboarding.py)
and [app/api/therapy_areas.py](pharma_ci/app/api/therapy_areas.py).

```
# 1) create the registry row (draft, disabled)
POST /therapy-areas                      {"key":"PBC","label":"Primary Biliary Cholangitis","enabled":false}

# 2) generate drafts (DeepSeek-backed)
POST /therapy-areas/PBC/drafts/ai                 # B2: synonyms / keyword_rules / competitors
POST /therapy-areas/PBC/drafts/ct-gov-query       # B4: Boolean OR query from synonyms
POST /therapy-areas/PBC/drafts/competition-groups # B1: from landscape sponsors

# 3) review + approve  (promotes each draft to the live config)
GET  /therapy-areas/PBC/drafts
POST /therapy-areas/PBC/drafts/{draft_id}/approve   # or /reject

# 4) activate (draft -> backfilling, enable, set query, enqueue backfill)
POST /therapy-areas/PBC/activate          {"ct_gov_query":"(\"Primary biliary cholangitis\" OR PBC ...)"}

# status / rollback
GET  /therapy-areas/PBC/onboarding
POST /therapy-areas/PBC/rollback          # failed/draft retry
```

**Engine equivalents** (what the endpoints call — usable from a script):
`onboarding.activate(db, key, ct_gov_query=...)`, `onboarding_generate.draft_config(db, key)` /
`build_ct_gov_query` / `persist_drafts`, `competition_suggest.suggest_competition_groups(db, key)`,
`config_drafts.approve_draft(db, id)`.

**Bulk** (hundreds at once): [scripts/bulk_onboard.py](pharma_ci/scripts/bulk_onboard.py) —
`python scripts/bulk_onboard.py specs.json` (dry-run) / `--apply`. Failure-isolated per indication.

---

## 4. Worked example — PBC, end to end (run live)

```
STEP 1  create        PBC | status=draft | enabled=False
STEP 2  DeepSeek drafts:
          synonyms      ['Primary biliary cholangitis','PBC','Primary biliary cirrhosis']
          competitors   ['Intercept','GSK','Genfit','CymaBay']        # the real PBC field
STEP 4  approve -> CT.gov query: ("Primary biliary cholangitis" OR PBC OR "Primary biliary cirrhosis")
STEP 5  activate -> backfilling, enabled, backfill enqueued
        backfill -> sync 80 trials + 24 readout catalysts -> live
STEP 6  enabled=True | status=active | in get_enabled_keys | is_valid_feed=True
```

The backfill also propagates the 80 trials into the authoritative `trial_indications` plane and pins the
keyword-rule slugs — so PBC is fully consistent across every membership-scoped read.

> This first real onboarding also flushed out three latent bugs (landscape-sync NameError, missing
> slug pin, missing trial_indications propagation) that the seeded indications never hit — now fixed and
> regression-tested (`76767c2`). Onboarding the *next* indication is clean.

---

## 5. Optional but recommended supporting config

- **Bind to MONDO (A6/B6)** — link the indication to its disease-ontology term so class inference and
  subtree rollups work. The 6 registry indications are pinned in
  [scripts/bind_indications_to_mondo.py](pharma_ci/scripts/bind_indications_to_mondo.py); for a new one,
  add a pin (the verified MONDO id, e.g. PBC = `MONDO:0005388`) or let the fuzzy resolver propose it,
  then `--apply`. Verify with `class_for_indication(db, key)` and `keys_under(db, ancestor_term)`.
- **Set the activity tier (P4)** — `PATCH /therapy-areas/PBC {"activity_tier":"standard"}`. `hot` =
  fastest cadence (flagship), `standard` = default, `longtail` = weekly, `paused` = no cadence. Only
  matters once the tier flags are activated.
- **Config template class (P3)** — defaults to `ci-default`; override per feed with
  `config_template_key` only if this indication needs different filter/alert defaults.
- **Recipients** — who gets its alerts (assignment-based when `RECIPIENTS_FROM_ASSIGNMENTS` is on).

---

## 6. Verify it's live

```python
indications.is_valid_feed(db, "PBC")          # True
indications.get_enabled_keys(db)              # includes PBC
# data:
SELECT count(*) FROM landscape_trials   WHERE upper(indication)='PBC';   # 80
SELECT count(*) FROM trial_indications  WHERE indication='PBC';          # 80 (membership plane)
SELECT count(*) FROM feed_competition_groups WHERE upper(feed_key)='PBC';
```
Then run the regression gate before any deploy:
`docker compose -p pharmaci_staging run --rm --no-deps api python tests/run_scaling_suite.py` (must be
ALL GREEN, incl. `test_zero_diff`).

---

## 7. Retiring / changing an indication (lifecycle)

All of these are in **Admin settings → Indications → Manage indications**: open a row's **Edit** drawer
(or use the inline tier/lifecycle controls). The API equivalents:

- **Re-sync now** *(live only)* — re-runs the landscape sync + trial-membership backfill on demand, e.g.
  right after you edit the CT.gov query, instead of waiting for the next scheduled cadence. Button in the
  Edit drawer; API `POST /therapy-areas/PBC/resync`. Idempotent (upserts); a re-sync failure leaves the
  indication **live** (it can never knock a live feed to `failed`). Drafts use **activate** instead.
- **Deprecate (retire)** — `PATCH /therapy-areas/PBC {"status":"deprecated"}` (set the **Lifecycle** to
  deprecated). The deprecate off-switch uniformly drops it from the engine: scheduler, sync, the canonical
  live-keys reader, `default_key`, and the alert/monitor sweeps all stop processing it (historical data is
  kept). **Reinstate** with `PATCH {"status":"active"}`.
- **Merge** — `POST /therapy-areas/{src}/merge {"into": dst}` aliases the old key to a target
  (non-destructive; history resolves to the target).
- **Rename** — alias-based, never a destructive key change.
- **Delete complete feed (purge)** — the irreversible one. In the Edit drawer, **Delete complete feed** →
  type the key to confirm → **Purge**. API `DELETE /therapy-areas/PBC/purge?confirm=PBC`. Unlike deprecate
  (a reversible off-switch that keeps the data), purge **deletes the indication AND all of its data** —
  every membership plane, config table, trial/landscape/catalyst/signal/article row, recipients and
  history keyed on it (discovered from the schema, so a newly-added feed-keyed table is purged too).
  Defaults cannot be purged. Use deprecate unless you truly want the feed and its corpus gone.

> **Note on `onboarding_status` vocabulary.** Pre-state-machine indications can carry legacy values
> (`active`/`error`) instead of the canonical `draft/activating/backfilling/live/failed/paused/archived`.
> Run [scripts/normalize_onboarding_status.py](pharma_ci/scripts/normalize_onboarding_status.py) once to
> map any operationally-live indication to `live` (idempotent; staging already normalized). The Re-sync
> button is gated on `live`, so normalize first if a clearly-live feed isn't offering it.

---

## 8. LLM provider note

Generation (B1/B2/B4 drafts, alert authoring) runs on **DeepSeek** (`deepseek-chat`) as the primary
provider — set in the `ai_model_configs` table (profiles `collation`/`alert`/`scrape`) with the key in
`.env`. Embeddings (semantic search/dedup) have no DeepSeek equivalent and use the OpenAI key. Change
the active provider/model any time from the **AI Settings** page (no restart) or by editing `.env` (keys
need a worker restart).

# Disease Ontology, Indications & the Onboarding Engine
> As of 2026-06-18. Part of the PharmaPulse CI Platform Architecture handbook.

## In one paragraph (plain English)
This is the part of the platform that knows **which diseases we are watching** and how to **add a new one without a developer**. Each disease we track is called an **indication** (the medical condition a drug is meant to treat — e.g. "MASH", a fatty-liver disease). The platform keeps a master list of these indications and connects each one to a public, standardized disease dictionary called **MONDO** so the system understands that, say, "alcoholic hepatitis" is just a specific kind of "alcoholic liver disease" and should roll up to it. The **onboarding engine** is the assembly line that takes a brand-new disease name (like "Breast Cancer HR+/HER2-"), wires up everything it needs to start collecting intelligence — keyword rules, news sources, a clinical-trials query, a config template — and flips it live, all from an admin screen with no code change and no server restart.

## Why it exists
The original product was hardcoded to three diseases (MASH, AUD, ALD) baked directly into the source code. To grow the business, the founder needs to track **hundreds or thousands** of indications, and adding each one cannot require an engineer editing code and redeploying. This subsystem turns "tracked diseases" from a code constant into **live data an admin controls**, and turns "add a new disease" from a multi-day engineering task into a **point-and-click wizard that goes live in minutes**. It is, in the code's own words, the platform's "scale-out engine."

## How it works, step by step

There are two layers to understand: (A) the **knowledge layer** — the disease dictionary and how our indications attach to it; and (B) the **onboarding flow** — how a new indication is born and goes live.

### A. The knowledge layer (ontology + registry)

1. **The registry** ([models/therapy_area.py](pharma_ci/app/models/therapy_area.py)) is the master list. One row per tracked indication, stored in the `therapy_areas` table. Each row has a short uppercase **key** (e.g. `MASH`, `BC_HRP`) used as the indication's tag everywhere, a human label, a ClinicalTrials.gov query, a keyword vocabulary, an on/off switch (`enabled`), an `activity_tier` (hot/standard/longtail/paused), and a link to its MONDO disease term (`ontology_term_id`).

2. **The ontology** ([models/ontology.py](pharma_ci/app/models/ontology.py)) is the disease dictionary. MONDO (the **Mondo Disease Ontology**, a free public standard at purl.obolibrary.org) is a giant, curated map of ~30,000 diseases, their synonyms, and how they relate ("alcoholic hepatitis IS-A alcoholic liver disease"). We load a copy of it into four tables: `ontology_terms` (one row per disease), `ontology_synonyms` (alternate spellings — "NASH" → "MASH"), `ontology_relations` (the parent→child hierarchy), and `ontology_xrefs` (cross-references to other code systems like MeSH and ICD-11).

3. **The hierarchy is a DAG, not a tree.** DAG = **Directed Acyclic Graph** — a family tree where a node can have *more than one parent*. MASH can roll up to both "Cardiometabolic disease" *and* "Liver disease" at once. The read logic in [ontology.py](pharma_ci/app/ontology.py) (`ancestors`, `descendants`) walks this graph up and down.

4. **Binding** is the bridge: each registry indication's `ontology_term_id` points at the right MONDO disease node. Once bound, the system can answer roll-up questions — "show me everything under Liver disease" — and can correctly tag content. Crucially, binding always points at the **broad** disease, never a sub-type (ALD → "alcoholic liver disease", *not* "alcoholic hepatitis", which is a child of it).

5. **Why binding matters for tagging:** when an article mentions "alcoholic hepatitis", `indication_keys_for` in [ontology.py](pharma_ci/app/ontology.py) resolves that phrase to its MONDO term, then walks **up** the graph (`registry_key_for_term`) to the nearest indication we actually track (ALD), and tags it ALD. Without this, a sub-type that became its own MONDO term would be silently dropped.

```
   PUBLIC STANDARD                OUR REGISTRY                CONTENT
   ──────────────                ─────────────               ────────
   MONDO disease graph    bind   therapy_areas row     tag   an article
   (alcoholic liver  ) <──────── ALD (enabled=true) ──────>  "alcoholic
        ↑ is_a                   ontology_term_id            hepatitis…"
   (alcoholic hepatitis)  ──── rolls UP to ───────────────> tagged: ALD
```

### B. The onboarding flow (new indication → live)

The headline experience is the **Onboarding Wizard** ([OnboardingWizard.tsx](src/onboarding/OnboardingWizard.tsx)), a 4-step screen: **name → generate → review → done**.

1. **Sources first (optional, scripted).** For the founder's curated indications, a one-time script ([scripts/import_bookmarks.py](pharma_ci/scripts/import_bookmarks.py)) loads a master bookmark spreadsheet of company press pages, news sites, regulators, guidelines, and ClinicalTrials.gov queries into the `Source` registry, each stamped with its `feed_key` (the indication). This is how the platform knows *where* to scrape for a disease.

2. **Create the registry row (draft).** The wizard calls `POST /therapy-areas` ([app/api/therapy_areas.py](pharma_ci/app/api/therapy_areas.py)). The new indication is created with `onboarding_status="draft"` and is **not yet live**. The key is validated (`validate_key` in [indications.py](pharma_ci/app/indications.py): uppercase, `^[A-Z][A-Z0-9_]{0,31}$`, not a reserved word like `ALL`).

3. **Generate draft config.** The "generate" step calls three generators ([onboarding_generate.py](pharma_ci/app/onboarding_generate.py)):
   - **Competition groups** — derived from real landscape sponsors (data-driven, no AI).
   - **CT.gov query** — a deterministic boolean-OR query built from the indication's keyword vocabulary (`build_ct_gov_query`).
   - **AI drafts** — ONE LLM call drafts synonyms, starter keyword rules, and competitor names (returns empty if the LLM is disabled — no-op, never crashes).
   Everything lands as **drafts** in the `config_drafts` table ([config_drafts.py](pharma_ci/app/config_drafts.py)). **Nothing is live yet** — this is the safety gate between AI/data generation and production config.

4. **Review & approve.** The analyst approves or rejects each draft. Approving **promotes** it to the live config table for that kind (`approve_draft`): keyword rules → `keyword_rules`, synonyms → appended to the indication's `keyword_terms`, competition groups → `feed_competition_groups`, etc. The Activate button is disabled until every draft is decided.

5. **Bind to MONDO.** In the Manage screen ([IndicationsAdmin.tsx](src/onboarding/IndicationsAdmin.tsx)) the analyst searches the ontology ("hepatocellular carcinoma") and clicks the matching disease to set `ontology_term_id`. This is what makes roll-ups and content tagging work for the new indication.

6. **Activate.** `POST /therapy-areas/{key}/activate` ([app/api/onboarding.py](pharma_ci/app/api/onboarding.py)) runs `onboarding.activate` ([onboarding.py](pharma_ci/app/onboarding.py)): it sets `enabled=true`, records the CT.gov query, and walks the **state machine** `draft → activating → backfilling`. If anything fails it lands on `failed` (never half-live) and can be rolled back.

7. **Immediate backfill.** Activation enqueues `onboarding_backfill` ([workers/onboarding_tasks.py](pharma_ci/workers/onboarding_tasks.py)), a background job that runs ONE clinical-trials sync right away (instead of waiting for the daily cron), propagates the results into the trial-membership tables, then flips `backfilling → live`. This is what makes "live in minutes" true.

8. **News flows automatically.** No new scheduled job is added per indication. The recurring fetch/dispatch loop reads the registry of **enabled** feeds each cycle, so the new indication's sources start getting scraped on the next pass.

```
WIZARD:  name ──▶ generate ──▶ review ──▶ activate ──▶ done
           │         │           │          │
           ▼         ▼           ▼          ▼
   create draft   3 gens →    approve/    state machine + backfill job
   (therapy_      config_     reject      draft→activating→backfilling→live
    areas row)    drafts      (promote)
```

## Key components & files

| Component | What it does | Where it lives (file) |
|---|---|---|
| `TherapyArea` model | The registry row: one tracked indication (key, label, CT.gov query, tier, enabled, MONDO link, config class) | [models/therapy_area.py](pharma_ci/app/models/therapy_area.py) |
| Indications accessor | The single cached "what do we track?" read layer; fallbacks for empty DB; key validation | [indications.py](pharma_ci/app/indications.py) |
| Therapy-areas API | CRUD + enable/disable, tier, rename, merge, purge, recipients (admin) | [app/api/therapy_areas.py](pharma_ci/app/api/therapy_areas.py) |
| Ontology models | The 4 disease-dictionary tables (terms, synonyms, relations, xrefs) | [models/ontology.py](pharma_ci/app/models/ontology.py) |
| Ontology service | normalize / ancestors / descendants / roll-up helpers / content→key tagging bridge | [ontology.py](pharma_ci/app/ontology.py) |
| Ontology API | Browse/search terms, ancestors/descendants, normalize a label | [app/api/ontology.py](pharma_ci/app/api/ontology.py) |
| MONDO ingest | Loads a MONDO release (OBO Graph JSON) into the ontology tables; streaming, idempotent | [scripts/ingest_mondo.py](pharma_ci/scripts/ingest_mondo.py) |
| Bind indications → MONDO | Pins each registry indication to its verified MONDO term; binds the default config class to the disease root | [scripts/bind_indications_to_mondo.py](pharma_ci/scripts/bind_indications_to_mondo.py) |
| Link registry → ontology | Backfills `ontology_term_id` by name match (non-destructive, fills NULLs only) | [scripts/link_registry_to_mondo.py](pharma_ci/scripts/link_registry_to_mondo.py) |
| Onboarding state machine | Guarded `onboarding_status` transitions + rollback; the "never half-live" guarantee | [onboarding.py](pharma_ci/app/onboarding.py) |
| Onboarding generators | Turn a disease name into DRAFT config (deterministic CT.gov query + one LLM pass) | [onboarding_generate.py](pharma_ci/app/onboarding_generate.py) |
| Config-draft store | generate → review → approve(promote)/reject; the safety gate before live | [config_drafts.py](pharma_ci/app/config_drafts.py) |
| Onboarding API | activate / rollback / resync / draft generate-review-approve endpoints | [app/api/onboarding.py](pharma_ci/app/api/onboarding.py) |
| Backfill worker | Immediate landscape sync on activate; `backfilling → live` | [workers/onboarding_tasks.py](pharma_ci/workers/onboarding_tasks.py) |
| Config templates | One config "blueprint" per disease-class, inherited by many indications | [models/config_template.py](pharma_ci/app/models/config_template.py), [app/api/config_templates.py](pharma_ci/app/api/config_templates.py) |
| Config resolver | `effective = template ⊕ overrides`; merge rules + inheritance chain + cache | [config_resolver.py](pharma_ci/app/config_resolver.py) |
| Class taxonomy | Infers a new indication's config class from its ontology position (nearest bound ancestor) | [class_taxonomy.py](pharma_ci/app/class_taxonomy.py) |
| Keyword rules | The analyst "strings" that route discovery + scraped content to a feed | [keyword_rules.py](pharma_ci/app/keyword_rules.py) |
| Re-tag backfill | Re-derives every article's *proposed* indication tags from the current registry/ontology | [retag.py](pharma_ci/app/retag.py) |
| Reconciler | Derives the cached `content_indications[]` array from the authoritative membership plane | [reconcile.py](pharma_ci/app/reconcile.py) |
| Feature flags | Runtime DB toggles for the scale-out engine — no `.env`, no restart | [feature_flags.py](pharma_ci/app/feature_flags.py), [FeatureFlagsAdmin.tsx](src/onboarding/FeatureFlagsAdmin.tsx) |
| Bulk onboard | Onboard a batch of 1,000–3,000 indications through the engine, failure-isolated | [scripts/bulk_onboard.py](pharma_ci/scripts/bulk_onboard.py) |
| Schema reconciler | Adds any missing columns to existing tables at boot so init never crashes | [scripts/reconcile_schema.py](pharma_ci/scripts/reconcile_schema.py) |
| Bookmark importer | Loads the founder's master source spreadsheet into the source registry | [scripts/import_bookmarks.py](pharma_ci/scripts/import_bookmarks.py) |
| Scaling admin hub | Tabs: Onboard wizard / Manage indications / Config templates / Scheduling health | [ScalingAdmin.tsx](src/onboarding/ScalingAdmin.tsx) |

## Key concepts & terms

- **Indication** — the disease/condition we track (the business unit of the platform). Identified by a short uppercase **key** (MASH, AUD, ALD, BC_HRP).
- **Therapy area / registry** — interchangeable with "indication" here; the `therapy_areas` table is the registry of indications.
- **MONDO (Mondo Disease Ontology)** — a free, public, standardized dictionary of ~30,000 diseases with synonyms and a hierarchy. The platform vendors (copies in) a release and reads from it.
- **Ontology** — a structured vocabulary: terms + synonyms + relationships + cross-references.
- **DAG (Directed Acyclic Graph)** — a hierarchy where a node may have multiple parents and there are no loops. MONDO is a DAG; so is the config-template inheritance.
- **Binding** — pointing a registry indication at its MONDO term (`ontology_term_id`).
- **Roll-up** — answering "everything under this disease" by walking the DAG down (descendants) or "what covering disease does this belong to" by walking up (ancestors).
- **Xref (cross-reference)** — a mapping from a MONDO term to another coding system (MeSH for PubMed/CT.gov, ICD-11 for clinical coding). Lets us query external sources without hand-curated lists.
- **Config template / class** — a reusable config blueprint for a *class* of diseases (e.g. "liver disease"). Many indications inherit one template; an indication stores only its *overrides*. `effective = template ⊕ overrides`.
- **Keyword rules ("strings")** — the analyst-authored search strings that route both Google-News discovery and scraped content to the right feed.
- **`onboarding_status`** — the lifecycle of a new indication: draft → activating → backfilling → live → paused/archived (with a `failed` recovery path). Orthogonal to `status` (active/deprecated).
- **Draft / promote** — generated config is staged as a draft; approval *promotes* it to the live config table. Nothing is live until approved.
- **Backfill** — running the data sync immediately on activation rather than waiting for the scheduled cron.
- **Feature flag** — a runtime on/off switch for an engine behavior, stored in the DB and read live (no restart for most).

## How it connects to the rest of the platform

- **Feeds in from:** the **Source registry** (where to scrape — populated by the bookmark importer) and **MONDO data files** vendored into `pharma_ci/data/mondo/`.
- **Feeds out to nearly everything:**
  - **Ingestion / scraping** reads the enabled-feed registry each cycle to know what to crawl; keyword rules route discovery and scraped content (see the Data Ingestion chapter).
  - **Content tagging / enrichment** uses `materiality.tag_indications` + the ontology bridge (`indication_keys_for`) to label each article with the indications it is actually about (LLM emits free-text disease names; the ontology turns them into keys).
  - **Clinical-trials landscape sync** runs each indication's `ct_gov_query`.
  - **Alerts & digests** use the registry tiers, roll-up groups, and per-indication recipients.
  - **LLM prompts** read the registry as a live vocabulary block (`llm_vocab_block`) instead of a hardcoded enum.
  - **Scheduling / scale-out** (tiers, dispatchers, caps) is governed by the feature flags in this subsystem.
- **Cross-references:** Data Ingestion & Scraping; Content Enrichment & Tagging; Clinical Trials Landscape; Alerts & Digests; Config & Feature-Flag control plane; Scheduling & Worker Fleet.

## Current state, gotchas & risks

- **MONDO ingest is a deliberate data op, not a boot step.** `ingest_mondo.py` is **not** wired into the startup chain (the docstring is explicit). The full ~105 MB release must be vendored and the script run by hand after each MONDO release. If it is never run, only the small **seeded** ontology (the ~6-term seed) exists — name-based binding still works for the seeded defaults but arbitrary disease names won't resolve.

- **Indication-to-MONDO terms are hand-pinned for the core set.** `bind_indications_to_mondo.py` hardcodes the verified MONDO IDs for MASH/AUD/ALD/PBC because fuzzy name-matching mis-hit ALD and AUD. New indications fall through to a by-name resolver and are reported as **"proposed"** (report-only) unless `--apply-fuzzy` is passed — they need human confirmation in onboarding. AUD is a known oddity: MONDO has no clean "alcohol use disorder" parent, so it's pinned to MONDO:0002046 (labeled "alcohol abuse"), the broadest cluster leaf.

- **"Disabled" is the real off-switch; "deprecated" is the retire switch.** `get_enabled_keys` excludes both `enabled=false` and `status='deprecated'`. A standalone PATCH can set `status='deprecated'` while leaving `enabled=true`; the reader handles that, but it's a subtle two-axis model an engineer should know.

- **Delete vs. disable vs. purge.** Hard `DELETE` is allowed **only on empty drafts with no corpus rows**. A live indication can be **disabled** (reversible) or **purged** (irreversible — deletes every row keyed on it across all tables, requires typing the key to confirm). The key is the immutable join token across the corpus, so **rename/merge are metadata-only** (alias insert + label flip), never a corpus rewrite — historical content tagged with the old key resolves via `therapy_area_aliases`.

- **The AI draft step is "plumbing complete, generation gated."** `draft_config` is one LLM call behind a config flip; with the LLM disabled it returns empties and the wizard simply produces no AI drafts. The competition-group and CT.gov-query generators are deterministic and work today.

- **Draft promotion is per-kind and partly stubbed by design.** Six kinds have promoters; the rollback path notes that *deterministic cleanup of config rows promoted during a failed activation awaits "B8 generation-provenance."* Until then, a failed activation resets the **state** to draft but the caller's single-transaction wrapping is what prevents a half-live promotion in the first place.

- **The registry cache is eventually-consistent (~1 s).** Reads are cached per-process with a 30 s TTL, version-stamped in Redis; a write calls `bump_registry_version` so all processes drop stale reads within ~1 s. If Redis is down it degrades to a plain 30 s cache (fail-open). So an admin edit can take up to ~1 s (or 30 s without Redis) to be seen everywhere.

- **`recipients_from_assignments` flag gates per-indication recipients.** The Manage screen lets you assign alert recipients, but they only take effect when that feature flag is on (the UI says so).

- **Config templates are tiny on purpose.** At 3,000 indications mapped onto ~30–80 classes, this table holds *tens* of rows, not a 2M-row dense per-feed config plane. Onboarding #3,001 adds **zero** template rows (it reuses a class) and infers its class from its ontology position via `class_taxonomy`.

- **Schema reconciler is a safety net for old databases.** `reconcile_schema.py` runs at boot and `ADD COLUMN IF NOT EXISTS` for any model column an existing table lacks (additive, never destructive) so init doesn't crash on a DB that predates a feature. It does **not** create missing tables — dedicated `create_*` scripts own those.

## What to know for the tech meeting

- **"Indications are data, not code."** The whole point of this subsystem is that the tracked-disease list lives in the `therapy_areas` table and is managed from an admin UI — adding a disease no longer needs an engineer or a deploy. *(Likely question: "Is anything still hardcoded?" Answer: there are fallback maps in `indications.py` used only when the table is empty, and the core MASH/AUD/ALD/PBC MONDO IDs are hand-pinned.)*

- **"MONDO is a free public disease dictionary; we attach our indications to it so diseases roll up correctly."** That's the elevator pitch for the ontology. *(Question: "How fresh is our MONDO copy?" — it's a manual ingest per release, not automatic.)*

- **"A new indication goes live in minutes via a 4-step wizard, and nothing is live until an analyst approves the generated config."** Emphasize the human-in-the-loop safety gate (drafts → approve → promote).

- **"Activation is a guarded state machine, so a failed onboarding is never left half-live."** draft → activating → backfilling → live, with a rollback to draft. Good answer to "what happens if onboarding fails halfway?"

- **"We can bulk-onboard thousands of indications, failure-isolated — one bad spec never breaks the batch."** That's the scale story (`bulk_onboard.py`).

- **"The scale-out engine is toggled by runtime feature flags from Admin — no `.env`, no restart for most."** Mention that a few flags (e.g. registry feed dispatchers) are `restart_required` because they're read at beat startup.

- **"Config is template-inherited, not duplicated per feed."** ~30–80 class templates serve thousands of indications; effective config = template ⊕ overrides. This is the cost/scaling argument.

- **Likely tech-team challenges to be ready for:**
  - *"Where does content tagging actually happen?"* — `materiality.tag_indications` unions keyword scan + ontology resolution + keyword-rule matches, intersected with enabled keys. The ontology bridge (`indication_keys_for`) rolls sub-types up to the tracked indication.
  - *"How do you handle a renamed/merged indication without rewriting the corpus?"* — alias table + key resolution; rename/merge are metadata ops.
  - *"What's the consistency model for the registry?"* — version-stamped TTL cache, ~1 s propagation via Redis, fail-open to 30 s.
  - *"What's still aspirational vs. wired up?"* — be honest: the AI draft generator is gated behind an LLM config flip, full MONDO ingest is a manual op, and deterministic cleanup of a failed activation's promoted rows awaits provenance tracking.

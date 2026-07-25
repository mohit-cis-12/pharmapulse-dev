# Scaling to 10 Indications — Study Overview

**Date:** July 2026
**Status:** Architecture study, not yet a build plan. No code has changed as a result of this study.

## TL;DR

- **The question:** the platform runs 4 indications today (BC_HRP live/hot/production-grade, MASH/AUD/ALD live but thin). Can it reach 10 as built, and if not, what changes first? This study is 8 docs answering that with code-verified evidence, not the June docs' design intent.
- **The answer: no, not as built.** Compute throughput, LLM cost/quality telemetry, config-onboarding, quality contamination, DB/storage hygiene, ops observability, and infra capacity all fail at some point between indication #4 and #10 — several (crawl-dispatch stagger, RAM headroom) are already failing *today*, not just at scale. See 03-scaling-bottlenecks.md.
- **The chosen target architecture is "platform-tiered"** (see 04-target-architecture.md): generalize the two things that are hand-written Python today (the BC_HRP-only scope gate, the bc_config file side-channel) into a versioned **indication pack** — git files as source of truth, synced into DB tables for shadow-lifecycle state — with a proactive vocab-collision check and a shadow-soak quality gate before any new indication reaches a client. Grafted in from the runner-up designs: per-tier Google-News pacing scopes, a staged (not one-shot) celery_worker split, and a RAM+CPU (not RAM-only) hardware upgrade.
- **Current-state numbers that matter most:** 943 sources (678 of them BC_HRP's), 17,462 articles, 428MB DB, source_crawl_runs growing ~19,100 rows/day with zero retention policy, and a 16GB host that is *already RAM-negative* at today's ~1.3 effective indications (celery_worker peak + resident Ollama + one live call ≈ 8.9GB against a hard 8GB WSL2 ceiling).
- **This study does not replace DOCS/Platform-Architecture or DOCS/scaling-plan** — it audits what those June docs got right (the registry shape), what July activated (registry dispatchers, article_feeds membership), and what July bypassed entirely for the one indication that actually scaled (BC_HRP has no ontology binding, no config template, and a hand-built side-channel the June docs never anticipated).
- **Read 01 → 07 in order** if you're new to this; jump straight to 03 (bottlenecks) and 04 (target architecture) if you already know the current system and just want the plan.

## Current State, By the Numbers

All figures are read directly from prod (July 2026) unless marked *(design intent)*. Sources: the subsystem map and bottleneck register compiled for this study; see 01-current-architecture.md for the full breakdown per subsystem.

| Dimension | Value | Note |
|---|---|---|
| Indications live in registry (`therapy_areas`) | 4 | BC_HRP (live, hot, production-grade), MASH/AUD/ALD (live, hot, thin — `keyword_terms` NULL, routed via code-fallback literals) |
| Sources | 943 | 678 linked to BC_HRP via `source_feeds`; MASH/AUD/ALD have 1 each |
| Articles | 17,462 | 83% (14,535) `filtered_out`, retained in full with no retention policy |
| `article_feeds` membership rows | 5,492 | BC_HRP 3,530 / MASH 1,620 / AUD 201 / ALD 141 |
| Database size | 428 MB | 122 tables, 379 indexes, only 11 tables FK'd to `therapy_areas.key` |
| `source_crawl_runs` (crawl audit hypertable) | 515,847 rows / 140 MB over 27 days | ~19,100 rows/day, **zero retention policy** — 33% of total DB size at ~1 indication-equivalent of source volume |
| Keyword rules per feed | BC_HRP 226 / MASH 3 / AUD 2 / ALD 2 | The real per-feed discovery + content-routing depth gap |
| Skill packs | 13 (6 mash-\*, 7 stemline-\*) | 4 of 7 Stemline packs untracked in git; 1 confirmed broken (`spec_format: boxed_readout` not a valid engine) |
| `llm_usage` ledger rows (30d) | 0 | The designed cost chokepoint records nothing except one live-transcription call site |
| Host | 16 GB RAM, Intel i5-1235U (2P+8E mobile CPU), WSL2/Docker VM capped at 8 GB | Already RAM-negative at today's load per the infra-capacity bottleneck: celery_worker peak (2.9 GB, uncapped) + resident Ollama (~1.5 GB) + one active live call (4.5 GB reserved) ≈ 8.9 GB against the 8 GB ceiling |
| Init chain | 112 `python scripts/*.py` invocations, ~10 min | Reproduces only MASH/AUD/ALD's config on a fresh boot — BC_HRP's `scripts/bc_config/` side-channel is absent from it entirely (disaster-recovery gap) |
| Uncommitted-config risk (live, not hypothetical) | 4 of 7 `stemline-*` skill packs untracked in git | `bc_config/` itself is fully committed and clean — the operator's prior memory note on this is stale; the risk moved to `skills/` |

## TL;DR of the Chosen Target Architecture

Full detail in [04-target-architecture.md](04-target-architecture.md); this is the one-paragraph version from the synthesis's `decision_summary`.

The winning design is **"platform"** (2 of 3 independent judge panels ranked it first; highest summed score across migration safety, onboarding cost, quality isolation, maintainability, infra/LLM cost, and frontend experience) because it is the only one of three candidate designs that answers the question every judge treated as decisive — *"what concrete mechanism stops indication #7 polluting indication #3, and who notices when it fails?"* — with an actual mechanism (a proactive vocab/keyword-collision check at draft→shadow promotion, plus a shadow lifecycle requiring a real precision scorecard before any client sees output) rather than a promise. It is also the only design with explicit LLM-cost governance (wiring `llm_metering` everywhere and capping the previously-ungoverned Opus `.docx` lane, ~82% of projected LLM spend).

The final architecture — internally named **"platform-tiered"** — takes "platform" as the base and grafts in six judge-endorsed ideas from the two runner-up designs ("evolve" and "shard") that don't contradict its philosophy:

1. **Hybrid pack persistence** — git-versioned bind-mounted files as source of truth, synced by one idempotent script into DB tables for runtime queryability and shadow-state, instead of a fully DB-resident model (preserves git diffability for hand-tuned calibration data).
2. **`therapy_areas.source_tier_budget`** as a first-class, queryable soft depth cap, defaulting new indications to standard/longtail cadence rather than BC_HRP's hot-tier depth.
3. **Per-tier Google-News pacing-scope sharding** (`google_hot`/`standard`/`longtail`) to push the ~6.3-indication pacing ceiling outward, not just tier depth down to fit under it.
4. **A staged, zero-risk `celery_worker` split** — rename queues under the existing worker first, physically split into dedicated services only after a soak — instead of a one-shot 3-way split.
5. **Per-indication-group Slack channel attribution** for health alerts, instead of one shared global channel.
6. **Pairing the RAM upgrade with a desktop-class (non-mobile) CPU**, not a RAM-only bump.

The honest ceiling, stated up front rather than discovered later: this architecture reaches **5–6 BC-density indications cleanly**. Reaching 10 requires most new indications to onboard at a deliberately thinner source/keyword-rule depth than BC_HRP (a policy decision the design enables via `source_tier_budget` but does not force) — because the Google News pacing ceiling and the crawl dispatcher's per-tick stagger are physical constraints (one egress path, one 12-req/60s budget, one 30-minute tick), not something further code cleverness removes.

## Reading Order

Read in numeric order if you're new to the system; each doc states what from the June prior art it supersedes or still relies on.

| Doc | Title | One-line summary |
|---|---|---|
| [README.md](README.md) | Study Overview | This document — the question, the answer, the map. |
| [01-current-architecture.md](01-current-architecture.md) | Current Architecture (as-built, July 2026) | What the system actually does today, verified against code — supersedes the June `Platform-Architecture` docs' drift. |
| [02-indication-coupling-audit.md](02-indication-coupling-audit.md) | Indication Coupling Audit | Every place an indication key is hardcoded, from `feed_scope.py`'s BC_HRP-only regex module down to frontend label maps — hard/soft/cosmetic severity. |
| [03-scaling-bottlenecks.md](03-scaling-bottlenecks.md) | Bottleneck Register at 10 Indications | The 7-dimension verdict (compute, LLM cost/quality, DB/storage, config-onboarding, quality-contamination, ops-observability, infra-capacity) with numbers, breaking points, and recommendations. |
| [04-target-architecture.md](04-target-architecture.md) | Target Architecture | The "platform-tiered" design this study lands on — indication packs, shadow lifecycle, generalized scope-rule engine, staged compute split. |
| [05-indication-onboarding-playbook.md](05-indication-onboarding-playbook.md) | Indication Onboarding Playbook | The concrete, step-by-step runbook for onboarding indication #5 and beyond under the new architecture — supersedes `ADD-AN-INDICATION.md`. |
| [06-capacity-and-cost-plan.md](06-capacity-and-cost-plan.md) | Capacity & Cost Plan | Hardware, DB growth, LLM spend, and backup-architecture projections at 5 and 10 indications. |
| [07-migration-roadmap.md](07-migration-roadmap.md) | Migration Roadmap | The 9-phase, additive-first sequencing from today's system to "platform-tiered," with validation and rollback per phase. |

## Relationship to Prior Art

Two prior-art doc sets exist and are **not edited by this study** — they stay as historical record, and each sibling doc above cites them by path where relevant.

### DOCS/Platform-Architecture/ (16 chapters, snapshotted 2026-06-18, + 05-claude-subscription-backend.md added 2026-07-13)

**What still holds:** the `therapy_areas` registry shape (`app/indications.py`, Redis-versioned TTL cache), the MONDO ontology design intent, the tier/cadence scheduling model, the ~80-table data model structure, the worktree-based deploy/promote flow (`12-deployment-environments-and-operations.md`), and the Claude-subscription backend chapter (`05-claude-subscription-backend.md`, July 13 — the one post-June doc, still accurate).

**What this study updates or supersedes:**
- `03-feed-filtering-dedup-and-news.md`'s "RED HERRING — `article_feeds`/`feature_flags` empty is expected" warning is now **inverted**: `INGEST_NM_EXPAND=true` and `article_feeds` is the live, authoritative membership plane (5,492 rows).
- `04-ai-llm-layer.md`'s embeddings story ("OpenAI-only, Voyage unused") is dead — embeddings run on local Ollama `bge-m3` by default today.
- `07-ontology-indications-and-onboarding.md`'s "indication #3,001 is a registry row, no code, no deploy" claim holds only for the registry row itself. BC_HRP — the indication that actually reached production quality — has `ontology_term_id=NULL`, `config_template_key=NULL`, and required a hand-built side-channel (`scripts/bc_config/` + `app/feed_scope.py` code + 7 client skill packs) the June design never anticipated. This is the central finding [02-indication-coupling-audit.md](02-indication-coupling-audit.md) documents in full.
- `10-auth-tenancy-and-permissions.md`'s tenancy plan (`scope_gateway.py`, `tenant_indication_grant`) is built and unit-proven but never run hot in prod (`tenants=0` rows) — this study's target architecture activates it behind a feature flag rather than assuming it's ready.
- `09-data-model.md` remains structurally accurate; this study's DB/storage findings (03, 06) add the growth and retention-policy gaps the June snapshot couldn't have seen.

### DOCS/scaling-plan/ (ADD-AN-INDICATION.md, GO-LIVE-RUNBOOK.md, 2026-06-15/16)

**What still holds:** the basic onboarding sequence shape (draft → generate → approve → activate → backfill) and the lifecycle-ops inventory (deprecate/merge/purge).

**What this study updates or supersedes:**
- `ADD-AN-INDICATION.md`'s claimed effort — "type a disease name, review, approve, activate — no code change and no deploy" — matched only the registry-row-plus-backfill step in practice. It omits everything BC_HRP's July productionization actually required: source curation + OPML import, `bc_config` vocab/asset/acronym loads, feed-scope calibration, subject-gate fixes, and skill-family authoring — roughly 4–6 calendar weeks of real work, not the docs' implied minutes. [05-indication-onboarding-playbook.md](05-indication-onboarding-playbook.md) replaces this claim with a measured playbook.
- `GO-LIVE-RUNBOOK.md`'s flag inventory is stale on at least one material point: it claims `CONFIG_TEMPLATE_ENABLED` was "already flipped true" 2026-06-16; prod `.env` has no such override today, and the config-template-resolver plane is effectively dormant (1 template row, `ci-default`, and BC_HRP doesn't reference it). Its safe-activation-order guidance for the other flags (`use_feed_dispatchers`, etc.) still held as of this study.

## How to Keep This Doc Set Alive

This study is a snapshot, like the June docs it audits — it will drift the same way. Re-open and update the relevant doc(s) (not necessarily the whole set) when any of the following happens:

- **A new indication goes live in `therapy_areas`.** Update the current-state table above and re-check whether [03-scaling-bottlenecks.md](03-scaling-bottlenecks.md)'s breaking-point estimates (e.g. "~6.3 BC-scale indications" on the Google pacing ceiling) have been crossed or invalidated.
- **`use_feed_dispatchers`, `CONFIG_TEMPLATE_ENABLED`, or any other scaling feature flag changes state** in prod `.env` or the `feature_flags` DB table — these are exactly the kind of silent drift that made the June docs stale within a month.
- **A migration phase from [07-migration-roadmap.md](07-migration-roadmap.md) ships** — mark it done, log any deviation from the plan, and update [04-target-architecture.md](04-target-architecture.md) if the shipped version differs from the designed one.
- **The host hardware changes** (RAM/CPU upgrade, or a topology split) — update [06-capacity-and-cost-plan.md](06-capacity-and-cost-plan.md)'s numbers; this is the single fastest-drifting figure in the set given the infra-capacity finding that the box is already RAM-negative today.
- **A cross-indication contamination incident occurs** (a MASH-in-BC-style leak, or its successor) — this is the signal that [02-indication-coupling-audit.md](02-indication-coupling-audit.md)'s severity ratings or [04-target-architecture.md](04-target-architecture.md)'s quality-isolation model need re-verification, not just a one-off bug fix.
- **Six months elapse with no update** — treat this whole set the way this study treated the June docs: assume drift, re-verify the current-state table against a live DB read before trusting any number in it.

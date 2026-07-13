# CI Scientists Live — Video / Event-Capture Extension

> Product name per Dikshant (2026-07-06): brand around **CI Scientists** (the platform's domain).
> "CI Scientists Live" in UI copy; internal code names stay `live_*` / `/live/*` / `src/live/`.

**Status:** Planning (authored 2026-07-06). Nothing in this folder is built yet.
**Scope:** Live capture of earnings calls, investor conferences, medical-congress sessions and KOL
webinars — schedule → watch → transcribe live → capture slides → structure → **SHIP** into the
production news feed, where the existing client-ready-output (CI Skill → branded .docx) flow takes over.

This folder is the complete blueprint: every document needed to build the extension without
re-deriving the platform context. All file:line references were verified against the repo on
2026-07-06 (branch `feat/onclive-kol-capture`).

---

## The idea in one paragraph

An analyst opens the **Live Events** tab, schedules "AstraZeneca Q2-2026 Earnings — 5:00 PM IST —
indication: BC_HRP" on the calendar. At call time she clicks **Go Live**, shares the webcast
tab/screen, and the Studio watches the call: every slide change is captured as a screenshot
(right pane — the "recall" reel she can scroll back through), while the audio is transcribed live
(left pane). She taps **Mark Q&A** when prepared remarks end. After the call, a post-processing
pipeline produces a clean, speaker-attributed transcript, structured Q&A pairs, extracted metrics
and an executive summary. She reviews/edits the artifact and clicks **SHIP** — a first-party
article lands in the BC_HRP news feed (slides + Q&A attached inline, exactly like CT.gov
trial-change sidecars), dedup makes later third-party coverage cluster *into* it, and the existing
"Run CI Skill" button generates the client-ready .docx from it.

## Document map

**Start here for the whole plan in one read:** [MASTER-PLAN.md](MASTER-PLAN.md) — the complete,
consolidated blueprint (all decisions folded in, incl. the Gemini-first transcription pivot). The
numbered docs below are the deep-dive references.

| Doc | Read it when you need… |
|---|---|
| [MASTER-PLAN.md](MASTER-PLAN.md) | **The full plan, top to bottom, in one document** |
| [00-EXECUTIVE-SUMMARY.md](00-EXECUTIVE-SUMMARY.md) | The why, the user journey, success criteria, MVP boundary |
| [01-CURRENT-PLATFORM-AUDIT.md](01-CURRENT-PLATFORM-AUDIT.md) | **Ground truth** — verified facts + file:line refs of everything we integrate with |
| [02-PRODUCT-SPEC.md](02-PRODUCT-SPEC.md) | Functional spec: personas, user stories, screens, acceptance criteria |
| [03-SYSTEM-ARCHITECTURE.md](03-SYSTEM-ARCHITECTURE.md) | Components, data flow, sequence diagrams, failure model, sizing |
| [04-DATA-MODEL.md](04-DATA-MODEL.md) | Full DDL for the `live_*` tables + relationships to existing schema |
| [05-API-CONTRACTS.md](05-API-CONTRACTS.md) | Every REST endpoint with request/response examples |
| [06-CAPTURE-PIPELINE.md](06-CAPTURE-PIPELINE.md) | Browser capture: screen/tab share, audio, slide-change detection algorithm |
| [07-TRANSCRIPTION-PIPELINE.md](07-TRANSCRIPTION-PIPELINE.md) | Two-pass ASR design (live + final), engine choice, latency budget |
| [08-STRUCTURING-LLM-PIPELINE.md](08-STRUCTURING-LLM-PIPELINE.md) | Post-call LLM stages with full prompt drafts + model routing/cost |
| [09-SHIP-INTEGRATION.md](09-SHIP-INTEGRATION.md) | **The bridge** — exact contract to publish into `articles`/`article_feeds` + sidecar |
| [10-FRONTEND-SPEC.md](10-FRONTEND-SPEC.md) | Routes, components, Studio layout mockups, exact insertion points |
| [11-SCHEDULING-CALENDAR.md](11-SCHEDULING-CALENDAR.md) | Event model, timezones, catalyst-calendar sync, reminders |
| [12-DEPLOYMENT-OPS.md](12-DEPLOYMENT-OPS.md) | New compose service, deps, disk budget/retention, tunnel considerations |
| [13-ROADMAP-PHASES.md](13-ROADMAP-PHASES.md) | Phase 0→3 build plan with task checklists and exit criteria |
| [14-TECH-DECISIONS-ADR.md](14-TECH-DECISIONS-ADR.md) | The 9 architecture decisions and why (capture, ASR, transport, storage…) |
| [15-RISKS-OPEN-QUESTIONS.md](15-RISKS-OPEN-QUESTIONS.md) | Risk register + the questions only Dikshant can answer |
| [16-TESTING-PLAN.md](16-TESTING-PLAN.md) | How to test a *live* pipeline without waiting for a live call |
| **[17-MODEL-PROVIDER-SWITCHING.md](17-MODEL-PROVIDER-SWITCHING.md)** | **UI-driven model/engine switching (Gemini/local/OpenAI/Groq/DeepSeek/Anthropic/Ollama) — AUTHORITATIVE for the model layer** |
| **[18-BUILD-READINESS.md](18-BUILD-READINESS.md)** | **AUTHORITATIVE build order + machine-checkable acceptance + verified-gap fixes + human gates — read before an autonomous build** |

Suggested reading order for implementation: 01 → 09 → 04 → 03 → 13, then the pipeline docs as
each phase needs them.

## Glossary

| Term | Meaning |
|---|---|
| **Event** | A scheduled thing to capture (earnings call, conference session…). Row in `live_events`. |
| **Session** | One capture run of an event (screen-share start → end). Row in `live_sessions`. An event usually has exactly one; retries/reconnects reuse it. |
| **Segment** | One chunk of transcript text with start/end timestamps. `live_transcript_segments`. |
| **Slide** | One captured screenshot, deduplicated by perceptual hash. `live_slides`. |
| **Marker** | Analyst-placed timestamp during the call: `qa_start`, `star`, `note`. `live_markers`. |
| **Artifact** | The structured output: exec summary, sections, Q&A pairs, metrics, final transcript. `live_artifacts` (versioned). |
| **SHIP** | Publishing the artifact into production: creates an `articles` row, attaches feeds, renders inline in the news feed. |
| **Sidecar** | Structured data attached inline to a feed item at read time — the pattern proven by CT.gov trial changes (`FeedNewsItem.trial_change`). |
| **Indication / feed** | A `therapy_areas` row. Currently 4 live: **MASH, AUD, ALD, BC_HRP**. |
| **Studio** | The live capture screen (left: transcript, right: slide reel). |
| **Recall reel** | The right-hand slide strip — scroll back through captured slides while the call continues. |
| **Two-pass ASR** | Fast local transcription during the call; higher-quality re-transcription of the full audio afterwards. |

## Naming conventions used throughout

- Backend module: `pharma_ci/app/live/` + router `pharma_ci/app/api/live_events.py` + worker `pharma_ci/workers/live_tasks.py`
- DB tables: `live_*` prefix
- API prefix: `/live/*` (JWT-authed like everything else)
- Celery queue: `live` (dedicated `live_worker` compose service)
- MinIO bucket: `pharma-ci-live`
- Frontend: `src/live/` components, `appMode === 'liveevents'`, RBAC section key `liveevents`
- Shipped articles: `content_type = "event_capture"`, `event_type ∈ {earnings_call, investor_conference, medical_congress, kol_webinar}`

## Relationship to sibling plans

- **DOCS/Congress-Coverage-Plan/** — congress *document* coverage (abstracts, embargoes). This
  extension supplies its missing "during-congress live session capture" capability; both use the
  same inline-sidecar + dedup architecture. See 01-audit §9 and 11-calendar §6.
- **DOCS/Platform-Architecture/** — the platform reference this plan is grounded in.
- **DOCS/redesign-design-prompt.md** — the Live Events tab slots into the Read|Work|Operate nav
  zones defined there.

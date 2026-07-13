# 13 — Roadmap & Phases

Estimates assume one experienced builder (or one Claude Code session per phase) on the existing
staging→prod flow. Each phase ends **demonstrable and shippable**; later phases never block
earlier value. MVP = Phases 0–2.

---

## Phase 0 — Foundation & calendar (≈ 2–3 days)

**Goal:** the extension exists — schedule events from a Live Events tab; nothing records yet.
There is also an independent **Phase 0-T** (TEXT provider-switching) that needs no live substrate
and can ship any time — see 18 §2 and 17 §3. **Build order and machine-checkable acceptance for
every phase are authoritative in [18-BUILD-READINESS.md](18-BUILD-READINESS.md)** (the exit demos
below are the human-readable version).

- [ ] **CREATE** `scripts/create_live_event_tables.py` (04 §2 — mirror `create_trial_change_tables.py`
      boilerplate; includes the `transcription_configs` DDL, 17 §4.1) + `scripts/seed_live_defaults.py`
      (sources row "CI Scientists Live", config seeds) **and WIRE both into the docker-compose init
      chain** (04 §0, 12 §1) — an unwired script = tables never created (18 §5 acceptance).
- [ ] SQLAlchemy models `app/models/live_event.py` + `app/models/transcription_config.py`
- [ ] **Register RBAC permission keys `liveevents` / `live.manage` / `live.ship` in
      `app/permissions.py`** (they do NOT exist today — `permissions.py` only has `config.ai_models`;
      18 §4/§7) + any permission catalog/seed
- [ ] `app/config.py`: all `live_*` + `groq_*` + text-role seed keys (17 §11); `live_asr_engine="gemini"`
- [ ] Router `app/api/live_events.py`: events CRUD + `/live/config` (05 §1, §6; source ASR options
      from the transcription registry, 17 §9) with RBAC + visible-indication filtering
- [ ] Catalyst sync on create/update/cancel (11 §4)
- [ ] Frontend: `LiveApp` shell + `CalendarPage` + `EventFormModal` + `EventPage` (static);
      TopNav tab + `appMode` wiring + FeedPage header button (10 §1)
- [ ] Tests: CRUD probe script (`tests/_auto/live-events-crud.mjs`); §5-Phase-0 acceptance in 18

**Exit demo:** create "AZN Q2 earnings, 29 Jul, 5 PM IST, BC_HRP" → appears on Live calendar,
catalyst calendar and `.ics`; visible only to BC_HRP-visible users. (Machine acceptance: 18 §5.)

## Phase 1 — Capture MVP (≈ 4–6 days)

**Goal:** a real call can be captured end-to-end: audio recorded + live transcript + slide reel.

- [ ] Compose: `live_worker` service, volumes, ffmpeg in Dockerfile, deps (12 §1)
- [ ] Session endpoints: create/preflight/chunks/slides/markers/segments-poll/end (05 §2)
- [ ] `workers/live_tasks.py`: `session_transcriber` loop (07 §2) + warm-model singleton +
      queue `live` routing + time-limit overrides
- [ ] MinIO bucket bootstrap + media proxy endpoint (05 §5)
- [ ] Studio frontend: capture stack (recorder/detector/uploader per 06), TranscriptPane,
      SlideReel, StatusBar, pre-flight panel (10 §2–3)
- [ ] Resilience: IndexedDB ring buffer, resume flow, degraded LEDs, local full-audio fallback +
      `/recover`
- [ ] Janitor v1 (chunk cleanup + disk gate) + `/live/health`
- [ ] Tests: detector unit fixtures + replay harness E2E (16 §2–3)

**Exit demo:** play a YouTube replay of an earnings call in a tab, Go Live, watch transcript +
slides appear live for 10 min, End — session `closed`, media in MinIO. Kill the browser mid-run
and resume without audio loss.

## Phase 2 — Structure, review, SHIP (≈ 4–6 days)

**Goal:** the shipped feed item — the product moment.

- [ ] `process_event` pipeline (primary): finalize audio → **Gemini whole-file transcribe+structure**
      (07 §0: upload audio+slides → one multimodal structured call → `live_artifacts`) →
      processing-progress endpoint + per-step retry. **Local-Whisper fallback path** (final ASR
      §3 + stages S1–S9) built behind the same engine interface for offline/no-egress/embargo events
      and per-stage Regenerate
- [ ] Review UI: ProcessingPage, ReviewPage tabs, QAEditor, SlideGallery, Regenerate, Finalize
- [ ] Artifact PATCH/finalize endpoints; versioning
- [ ] SHIP: `app/live/ship.py` + endpoint; `enrich_article(manual_ship, analysis_overrides)`
      change; EVENT_WEIGHT + template-map additions; embedding/dedup verification (09 §2–5, §10)
- [ ] Sidecar: `EventCaptureSidecar` schema + read fn + feed/article attach (09 §6)
- [ ] Feed/article frontend: badge, `EventCaptureInline`, `EventCapturePanel` (10 §6)
- [ ] Re-ship / unship + stranded-sweep awareness (09 §8–9)
- [ ] Tests: ship E2E incl. date-filter visibility + CI-Skill .docx run (16 §5)

**Exit demo (the full story):** schedule → capture a replayed call → processing ≤ 20 min → edit
two Q&A pairs → SHIP to BC_HRP → item in the feed with badge + inline slides/Q&A, correct date
under the From/To filter → Run CI Skill → branded earnings .docx.

## Phase 3 — Intelligence & scale (ongoing, prioritized backlog)

| Item | Notes | Size |
|---|---|---|
| Notifications: T-15 bell + "artifact ready"; email/Slack later | 11 §5 | S |
| Acoustic diarization upgrade slot | pyannote or cloud; fills `speaker` better | M |
| Metrics → catalysts/graph: guidance dates & announced milestones become catalyst rows; assets/KOLs into kg_nodes | Platform-Architecture/05 fit | M |
| Congress mode: bulk session create, day lanes, back-to-back handoff, embargo gate wiring | with Congress-Coverage-Plan Phase 2 | M–L |
| Earnings-calendar auto-propose (IR RSS/API watchlist) + ICS import | 11 §6 | M |
| Meeting-bot capture (server-side joiner) for unattended events | ADR-001 alt | L |
| Dedicated live-capture .docx template + auto-PPTX deck from starred slides (app/export engine) | reuses P092 export | M |
| WebSocket transport upgrade; audio scrubber in review; slide OCR captions | ADR-002 revisit | M |
| Cloud ASR escalation config + quality A/B harness | 07 §8 | S |
| Multi-tenant/second-analyst concurrency polish (two simultaneous events) | 11 §7 | M |

## Dependency order & parallelism

Phase 0 → 1 → 2 strictly (each consumes the previous layer). Within Phase 1, backend
(worker+endpoints) and frontend capture stack can proceed in parallel after the API contract
(05) is frozen — it is, by this folder. Within Phase 2, structuring (backend) and Review UI
(frontend) parallelize the same way; SHIP work should land last and atomically (it touches
`enrich_tasks.py`).

## Suggested first PR slicing

1. `feat(live): schema + events CRUD + calendar UI` (Phase 0 complete — small, reviewable)
2. `feat(live): capture studio + live transcription` (Phase 1; biggest PR — consider splitting
   worker vs studio)
3. `feat(live): post-processing + artifact review`
4. `feat(live): ship to feed + sidecar rendering` (the `enrich_tasks.py` diff gets its own review
   attention — byte-identical when `manual_ship=False`)

## Definition of done (MVP)

All Phase-0–2 exit demos pass on **staging** with a replayed real call; one **real live call**
captured in production; the shipped item consumed by the normal feed workflow (filters, skill
docx) with no special-casing; janitor + health card live; docs in this folder updated where
reality diverged.

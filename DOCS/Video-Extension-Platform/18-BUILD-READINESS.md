# 18 — Build Readiness (for an autonomous build loop)

> **AUTHORITATIVE for build order and acceptance.** If you are a hands-off loop building this
> platform: read this file and [17-MODEL-PROVIDER-SWITCHING.md](17-MODEL-PROVIDER-SWITCHING.md)
> first, then [MASTER-PLAN.md](MASTER-PLAN.md). Build in the order in §2. Do not start a phase
> until the previous phase's acceptance gate (§5) passes. Honor the guardrails (§8) and the human
> gates (§3) — some steps you cannot and must not fake. Produced from an adversarial hardening pass
> (workflow `ci-live-provider-switching-and-hardening`, 2026-07-06): 47 gaps found, 14 verified.

---

## 1. What this doc guarantees

The 00–16 docs describe the product; 17 fixes the model layer; **this doc closes the gaps that
would make a hands-off loop stall, thrash, or silently ship the wrong thing.** The single most
important finding: **the entire live-event substrate does not exist in the repo yet** (verified —
no `live_events` tables, no `app/live/`, no `workers/live_tasks.py`, no
`scripts/create_live_event_tables.py`, no `live_asr_*` config keys, no `liveevents`/`live.*`
permission keys). Every doc that says a file is "delivered as …" means **create it**, not "it
exists." Build bottom-up.

---

## 2. Build order (dependency graph — do not reorder)

```
PHASE 0-T  TEXT provider-switching        ── independent, needs NO live substrate; ship first, smallest
   │        (17 §3: widen VALID_PROFILES, _profile_defaults, ai_settings, ProfileCards)
   │
PHASE 0    Foundation                      ── MUST precede all AUDIO work
   │        - permission keys: liveevents / live.manage / live.ship  → app/permissions.py (+ catalog/seed)
   │        - create pharma_ci/scripts/create_live_event_tables.py (mirror create_trial_change_tables.py
   │          boilerplate) with the live_events/live_sessions/live_audio_chunks/live_transcript_segments/
   │          live_slides/live_markers/live_artifacts/live_ship_log + transcription_configs DDL (04 §2, 17 §4.1)
   │        - WIRE it into docker-compose.yml init chain AFTER create_event_tables.py (:99), BEFORE
   │          create_orphan_tables.py/create_missing_tables.py (:103-104), FOLLOWED BY seed_live_defaults.py
   │        - create seed_live_defaults.py: the "CI Scientists Live" sources row (09 §2), config seeds
   │        - SQLAlchemy models app/models/live_event.py + transcription_config.py
   │        - app/config.py: all live_* + groq_* + text-role seed keys (17 §11)
   │        - Celery queue 'live' + task routes + time limits (04 §5)
   │        - events CRUD router app/api/live_events.py + catalyst sync + /live/config (05, 11)
   │        - frontend LiveApp shell + Calendar + Event form + the "CI Scientists Live" tab (10)
   │
PHASE 1    Capture MVP                      ── needs Phase 0 tables + worker
   │        - workers/live_tasks.py::session_transcriber (local faster-whisper live pane, if Q-LIVE=A)
   │        - session endpoints, MinIO bucket, media proxy, Studio frontend (05, 06)
   │
PHASE 2    Structure + AUDIO switching + SHIP   ── needs Phases 0-1 + the §3 smoke gate
   │        - app/live/transcription.py engine registry + transcription_configs API + settings UI (17 §4-9)
   │        - workers/live_tasks.py::process_event (17 §5 engine-identity branch)
   │        - app/live/structuring.py (S1-S9 for the whisper path) + event_exec_summary
   │        - SHIP: app/live/ship.py + enrich_article(manual_ship, analysis_overrides) (09, §5 below)
   │        - sidecar EventCaptureSidecar + feed/article rendering
```

**Parallelism:** 0-T is fully independent (do it any time). Within Phase 0, backend and the
calendar frontend parallelize once 05 is frozen (it is). Within Phase 2, the transcription engine
(backend) and the LiveTranscriptionSettings screen parallelize; SHIP lands last and atomically.

---

## 3. Human gates & things the loop must NOT fake

| Gate | Why the loop can't do it | What the loop DOES instead |
|---|---|---|
| **A real live earnings call** ("one real call in production", human shares screen) | Inherently manual; requires a scheduled real event + a person | Build and verify everything against the **synthetic replay fixture** (§6). Mark the real-call validation as a HUMAN acceptance step, do not attempt to produce one. |
| **Real recorded-webcast fixtures** (`earnings-60min.mp4`, golden WAVs + hand-corrected transcripts, 16 §1) | Copyrighted third-party media + human transcription; cannot be fabricated | Generate the **synthetic** fixture (§6): a scripted fake-earnings transcript → TTS/`wave`-silence audio, and PNG slides → `ffmpeg` MP4. Real fixtures are an optional human upgrade. |
| **Provider API keys** (Gemini, Groq, OpenAI, Anthropic) | Secrets the loop does not hold | Build against the **local/keyless** engines (faster_whisper, ollama) for self-tests; leave cloud engines behind the Settings UI + env keys; the `response_schema` smoke gate (below) runs only if `GEMINI_API_KEY` is present, else it is a documented amber "unverified" state, NOT a build failure. |
| **Cloud pricing promises** | Rates drift | `COST_RATES` carry a "verify at build" comment; never assert them as guarantees. |

---

## 4. Pre-Phase-2 acceptance gates (must pass before the AUDIO deliverable is trusted)

1. **`response_schema` smoke gate (Gemini multimodal).** Before relying on `want_structured=True`:
   run a real one-off call — upload a tiny `audio.webm` via the Files API + one `generate_content`
   with `response_schema=LIVE_ARTIFACT_SCHEMA` on the pinned `google-genai>=1.0,<2` — and record the
   outcome. **PASS** → use the structured path. **FAIL or no key** → wire the specified degrade
   (`response_mime_type='application/json'` + schema-as-prompt-text + `from app.llm import
   _extract_json` + pydantic-validate + one repair retry + fail-visibly) and mark the structured
   path "degraded". This is a *checked precondition*, not a runtime hope (17 §4.3, §12.7).
2. **`faster-whisper` installed.** `faster-whisper>=1.0` added to `requirements.txt` and imports;
   first `WhisperModel(...)` construction (cold ~1.2 GB HF download) succeeds and is cached in the
   `whisper_models` volume; `warm()` surfaces the download as amber, not red (17 §8, 12 §1).
3. **Permission keys exist.** `liveevents`, `live.manage`, `live.ship` are registered in
   `app/permissions.py` (and any permission catalog/seed) — verified before any `/live/*` endpoint
   that gates on them is exercised.

---

## 5. Per-phase machine-checkable acceptance (replace the human-demo narratives in 13)

Each criterion is a concrete assertion a loop can run. These SUPERSEDE 13-ROADMAP's prose exit
demos for self-verification purposes.

**Phase 0-T (text switching):**
- `GET /ai-settings` returns `event_structuring` + `event_exec_summary` with their §3.1 defaults.
- `PUT /ai-settings/event_structuring {provider:"ollama",model:"gemma3:4b"}` → 200; re-GET reflects it.
- `PUT /ai-settings/bogus_profile` → 404. `PUT` without `config.ai_models` → 403.
- Existing profiles (`collation`/`alert`/`scrape`/`embeddings`) round-trip unchanged (regression).
- Frontend: the 2 (+1 conditional) ProfileCards render and save (node/Playwright probe).

**Phase 0 (foundation):**
- `docker compose up` init chain runs `create_live_event_tables.py` with **no error**; then
  `\dt live_*` shows all 8 live tables + `transcription_configs`; `\dt` grep shows the script IS in
  the compose chain.
- `grep -R "REFERENCES articles" pharma_ci/scripts/create_live_event_tables.py` → **empty** (no FK
  to the hypertable — verified-gap #6 correction; the rule already holds, this is the guard).
- `POST /live/events {…BC_HRP…}` → 201; a matching `catalysts` row exists; a user without BC_HRP
  visibility gets it filtered (RBAC).
- `GET /live/config` sources ASR engine/model options from the transcription registry (not a
  hardcoded list) — same `engines` values as `GET /transcription-settings` (17 §9).

**Phase 1 (capture):**
- Synthetic replay (§6) → `POST /live/events/{id}/sessions` → chunk upload (idempotent seq replay
  returns `dup:true`) → `GET …/segments` returns ≥1 segment; slide POST near-dup guard drops a
  repeat; `POST …/end` → session `closed`; media keys exist in MinIO.
- Kill+resume mid-run leaves **no seq holes** (resilience script, 16 §3).

**Phase 2 (structure + switching + ship):**
- **Switching:** `resolve_transcription_engine` unit matrix — `medical_congress→faster_whisper`,
  `embargo_at set→faster_whisper`, `_is_online()=False→faster_whisper`, explicit
  `config.asr_engine` override honored, DB row honored, env default honored (17 §4.2).
- `_fallback_chain` ends in `faster_whisper` and is de-duped; a force-local event with no local
  engine **raises** (never degrades to cloud).
- `GET/PUT/POST-test /transcription-settings` round-trip with a mocked engine; `has_api_key` never
  leaks the key; PUT/test 403 without `config.ai_models`; `PUT engine` not in `ENGINE_MATRIX[role]`
  → 422.
- Process a synthetic call on `faster_whisper` (keyless) → `live_artifacts` populated with the
  **exact** §6 schema field names (`t_ms`, `qa_pairs[].idx/t0_ms`, `highlights[].feed_key/why/weight`);
  `full_md` non-empty.
- **SHIP:** finalize → `POST /live/events/{id}/ship {feed_keys:["BC_HRP"]}` → an `articles` row with
  `content_type='event_capture'`, `event_date` = call time; `GET /feed/BC_HRP?date_from=…&date_to=…`
  around the call date **includes** it with the `event_capture` sidecar; `POST
  /articles/{id}/alert/skill` returns a .docx; re-ship updates (no duplicate).
- **Regression (load-bearing):** `enrich_article.delay(id)` with **no** `manual_ship` produces
  byte-identical behavior to today (golden-output diff — verified-gap #9 / #28).

---

## 6. Self-verification harness the loop CAN build (no human, no copyrighted media)

The replay harness (16 §1) depends on a real webcast the loop can't obtain. Build this **synthetic**
substitute so the loop self-tests end-to-end:

1. **`fixtures/synthetic-earnings-script.md`** — a hand-writable fake earnings-call transcript
   (CEO prepared remarks with 2-3 numeric "metrics", an operator Q&A with 3 analyst questions naming
   firms), authored by the loop.
2. **`fixtures/synthetic-earnings.wav`** — generated from the script by the stdlib `wave` module
   (silence-timed to the segment durations) or a local TTS if available. Deterministic, committable.
3. **`fixtures/synthetic-slides.mp4`** — `ffmpeg` from ~10 PNG slides (title cards the loop draws),
   20 s each, with one animated transition + one embedded-video span (the detector torture case).
4. **`fixtures/synthetic-transcript.json`** — the known-good final segments (the script itself), so
   the structuring stages and the §6 schema can be asserted **without** running ASR or any cloud call.
5. The probe WAV (`wave`-generated 16 kHz mono silence) for the Test-connection button (17 §8).

Register all under `tests/_auto/` per the suite convention (standalone node/py scripts,
`qa-sweep.mjs` harness, screenshots to `shots/`). The synthetic fixture drives Phases 1-2 acceptance;
real fixtures (if a human supplies them) raise fidelity but are never required for the loop to pass.

---

## 7. Load-bearing inline corrections the loop depends on (checklist)

These are the confirmed doc fixes (applied to the docs; listed here so the loop can verify the
sources agree). Each: the corrected fact + how to check.

- [ ] **`live_asr_engine` default = `gemini`** in `config.py`, 04 §5, 07 §6, 14 §64, MASTER §185; `gemini`
  is the PRIMARY transcription engine, `faster_whisper` the terminal fallback (17 §1/§12.1). *Check:*
  no doc sets the default to `faster_whisper`.
- [ ] **`LIVE_ARTIFACT_SCHEMA` field names** are the 17 §6 set with **`t_ms`** canonical everywhere;
  04 §2 `live_artifacts` and 08 §3 (S4/S5/S6) match it (no `t_idx`/`t0_idx`). *Check:* grep 08 for
  `t_idx` → empty.
- [ ] **`live_events.config` reserves `asr_engine`** (04 §2 comment). **No `force_local` key** —
  force-local derives from `event_type=='medical_congress'` OR `embargo_at IS NOT NULL` (17 §4.2 #1).
- [ ] **`enrich_article` gains `manual_ship: bool=False, analysis_overrides: dict|None=None`** after
  `article_id` (it's a bound Celery task `enrich_article(self, article_id)` invoked as `.delay(...)`;
  Celery passes kwargs fine). Called `enrich_article.delay(article_id, manual_ship=True,
  analysis_overrides={...})`; the relevance-gate bypass adds `and not manual_ship` at
  `enrich_tasks.py:218`; overrides applied just before the analysis-row persist. Defaults reproduce
  today's behavior byte-for-byte. The stranded-sweep re-enqueue detects a live-ship article
  (`live_ship_log.article_id`) and re-enqueues with `manual_ship=True` (09 §3/§9).
- [ ] **`content_type='event_capture'` survives enrichment:** `derive_content_type(url)` is URL-only
  and returns `news|trial_update|filing` — it must **pass through** an already-set `event_capture`
  (add a guard so enrich never clobbers the ship-set content_type). *Check:* a shipped article keeps
  `content_type='event_capture'` after enrich.
- [ ] **Template ids are real, not placeholders:** read the `id:` frontmatter of
  `TEMPLATES/earnings-call.md` and `TEMPLATES/conference-news.md` and add those exact ids to
  `_EVENT_TYPE_TO_TEMPLATE_ID` (`alert_templates.py:47-57`) for `earnings_call`/`investor_conference`/
  `medical_congress`. *Check:* "Run CI Skill" on a shipped event returns a .docx.
- [ ] **Ship feed_keys must be real `therapy_areas` keys** — `attach_article_to_feeds` silently drops
  unknown keys (`membership.py:143` `WHERE ta.key`). Validate `feed_keys ⊆ therapy_areas` in the ship
  endpoint and 4xx on a bad key rather than silently dropping (09 §2 hardening).
- [ ] **Canonical step name `gemini_transcribe_structure`** (03 §4 fixed from `gemini_structure`).
- [ ] **`catalyst_type` is free-text `String(48)`** (not an enum) — `'earnings'`/`'conference'` are
  valid in-use values (`models/intelligence.py:179`); 11 §4 is correct as-is.

---

## 8. Guardrails for the loop (do NOT do these)

- **Do NOT set `live_asr_engine="faster_whisper"`** — it silently skips the Gemini deliverable and
  passes tests (the most dangerous silent failure). Default is `gemini` (17 §12.1).
- **Do NOT invent a `force_local` config key** — compliance derives from `event_type`/`embargo_at`.
- **Do NOT treat `create_live_event_tables.py`, `workers/live_tasks.py`, `app/live/`,
  `app/live/structuring.py`, or the `live_*` tables as pre-existing** — create them (Phase 0),
  wire the script into docker-compose, or every downstream step fails with "relation does not exist"
  / import errors.
- **Do NOT add `CREATE EXTENSION pgcrypto`** — `gen_random_uuid()` is a core PG13+ built-in on the
  `timescale/timescaledb-ha:pg16` image; the ~20 existing `create_*_table.py` scripts prove it.
- **Do NOT put transcription (audio) through `app/llm.py`** — different SDK shape; it lives in
  `app/live/transcription.py`. And **do NOT add `groq` to `VALID_PROVIDERS`** (that set is chat-only);
  groq lives only in the transcription registry.
- **Do NOT commit a hand-authored binary WAV** — generate the probe/fixture WAV via the stdlib `wave`
  module (a text loop cannot author a valid RIFF/WAV header).
- **Do NOT block on the live-pane toggle (Q-LIVE), Q5, or Q6** — build the code path behind a config
  flag with the documented defaults (Q-LIVE=A, Q5=auto-offer, Q6=Gemini-flash exec-summary,
  switchable) and continue; these are user preferences, not build blockers.
- **Do NOT ship `live_structuring`** unless the live pane actually calls it (else it's a dead profile).

---

## 9. Definition of done (whole platform)

The loop can autonomously reach **"MVP-complete pending human validation"**: all §5 acceptance gates
pass on the **synthetic** fixture on staging; 0-T + Phases 0-2 built in order; §7 corrections verified;
§4 gates green (or the Gemini path explicitly marked "degraded" when no key). The remaining step —
**one real live call captured in production** and confirmed end-to-end (feed item + .docx) — is a
**human gate** (§3): the loop must stop and hand off, not simulate it. Report status honestly: which
gates passed, which are amber (no cloud key), and the exact human step remaining.

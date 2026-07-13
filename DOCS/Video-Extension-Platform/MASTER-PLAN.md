# CI Scientists Live — Master Plan (full, consolidated)

**One document, the whole plan.** This is the complete, current-state blueprint for the
live event-capture extension, with every decision from the 2026-07-06 design conversation folded
in (including the Gemini-first transcription pivot). The 17 numbered docs in this folder are the
deep-dive references; this master reads top-to-bottom and points to them for detail.

- **Status:** Planning. Nothing built yet. Authored/updated 2026-07-06 on branch
  `feat/onclive-kol-capture`.
- **Product name:** **CI Scientists Live** (branded around the CI Scientists platform).
- **Owner:** Dikshant. **Users:** the CI team (each with their own login; this device hosts it).
- **Ground truth for platform facts:** [01-CURRENT-PLATFORM-AUDIT.md](01-CURRENT-PLATFORM-AUDIT.md)
  (file:line verified). If code ever contradicts this plan, the code wins — re-verify.

---

## 1. The vision

The highest-value CI moments of a quarter — earnings calls, investor conferences, medical-congress
sessions, KOL webinars — happen live in one hour and today reach the platform only second-hand and
late (a PR at market open, trade write-ups hours later, a transcript the next day), none carrying
the slides, none structured as prepared-remarks + Q&A. **CI Scientists Live** lets the analyst who
actually attends the call turn that hour into a first-party, structured, client-ready feed item.

The flow, in one line:
**schedule → go live & share screen → capture slides + audio → transcribe & structure (Gemini) →
review/edit → SHIP into the news feed → one-click client .docx.**

**Earnings calls are the priority use case;** congress sessions come later (Phase 3).

---

## 2. End-to-end user journey

```
Feed UI ──[🎥 CI Scientists Live tab]──▶ Calendar ──[+ New event]──▶ Event form
   title · company/ticker · type · indication(s) [MASH|AUD|ALD|BC_HRP] · date+time+tz · webcast URL
        ──▶ event card (scheduled)  ──▶  [Go Live at T-15]

STUDIO (live):
   share the webcast tab/screen (+ audio) → slides auto-captured to the right "recall reel"
   → (optional) live transcript on the left → Mark Q&A / notes as they happen → End

PROCESSING (after End):
   concat audio → Gemini whole-file transcribe + structure (transcript, Q&A, metrics, summary)
        ──▶ artifact (draft)

REVIEW & EDIT:
   Summary | Sections | Q&A | Slides | Transcript | Metrics — everything editable → Finalize

SHIP:
   → first-party article in the chosen indication feed(s), slides + Q&A inline (sidecar),
     correct call date, dedup makes later coverage cluster into it
        ──▶ "Run CI Skill" → branded earnings .docx (existing flow)
```

Full functional spec, personas, acceptance criteria: [02-PRODUCT-SPEC.md](02-PRODUCT-SPEC.md).

---

## 3. Decisions locked (from the conversation)

| Topic | Decision |
|---|---|
| **Own system** | Not a third-party service — an extension of the existing CI Scientists platform, hosted on this same Windows box, one deploy, shared auth/tunnel (ADR-003). |
| **Transcription engine** | **PRIMARY = Gemini whole-file** (automates Dikshant's proven manual workflow). Local Whisper = offline/no-egress fallback + optional live pane. (ADR-004 revised; §6 here.) |
| **No GPU** | CPU-only box confirmed → the local fallback uses small/int8 models; the primary path offloads to Gemini so no heavy local compute. |
| **Chunk word-loss worry** | Eliminated by construction — whole-file transcription has no chunk seams (§6). |
| **Live lag** | 10–12 s acceptable (only relevant to the optional live pane). |
| **Recording scope** | Capture + transcription only. **No clipping / no video editing.** Full-session video OFF by default. |
| **"Recall"** | Was a mispronunciation — means the **recall reel** (scrollable slide history), not a Recall.ai bot. |
| **Multi-user** | Yes — teammates use their own IDs/passwords; existing JWT + RBAC gates the section. |
| **Priority** | **Earnings calls first;** congress mode is Phase 3. |
| **Name** | "CI Scientists Live" (internal code stays `live_*`). |
| **DeepSeek** | Text-only — no speech model; used for text-structuring only, not ASR. |

**Open toggles (safe defaults chosen; confirm when convenient — [15](15-RISKS-OPEN-QUESTIONS.md) §2):**
1. **Live pane (Q-LIVE):** default **A** = lightweight local live transcript for follow-along;
   **B** = slide reel + audio meter only during the call (simpler; drops the live transcriber
   from Phase 1). Deliverable comes from Gemini either way.
2. **Auto-alert on ship (Q5):** default **yes** (a shipped high-materiality call offers a
   pending-review alert, human-approved as always).
3. **Exec-summary model (Q6):** default **Gemini-only** (it already writes the summary); optional
   separate model for tone later.
4. **Meeting platforms (Q2-detail):** which apps carry your calls in practice (browser webcast /
   Zoom / Webex / Teams) — tunes the capture guidance, not the architecture.

---

## 4. Architecture at a glance

```
Browser (Chrome/Edge)                       api (existing FastAPI container)          live_worker (NEW service)
  CI Scientists Live UI (src/live/)   ──▶    /live/* routers                     ──▶   Celery -Q live
  ├ Calendar / Event CRUD                    ├ events CRUD, session lifecycle           ├ (opt) live transcriber (local Whisper)
  ├ STUDIO                                   ├ chunk & slide upload, segment poll        ├ process_event:
  │  ├ getDisplayMedia(tab|screen,audio)     ├ artifact CRUD, SHIP, media proxy          │   finalize audio →
  │  ├ MediaRecorder (opus 5s)               │                                           │   GEMINI whole-file transcribe+structure
  │  ├ SlideDetector (dHash 1fps)            ├ writes → live_* tables (Postgres)         │   (fallback: local Whisper + S1–S9)
  │  └ upload/poll (IndexedDB buffer)        ├ chunks → live_media volume                └ janitor (retention/disk)
  └ Review & Ship UI                         └ slides/audio/artifact → MinIO pharma-ci-live
                                             enqueues Celery tasks on queue "live"
Reused as-is: postgres (articles + live_*), redis (broker), minio, ollama (embeddings),
              enrich queue (at SHIP), catalyst calendar, CI-Skill .docx runtime, JWT/RBAC.
```

- **Transport:** plain chunked HTTP + short-poll (no WebSocket — the backend has none, and the
  loop needs only ~0.2 up / 0.4 down req/s). ADR-002. Full sequences:
  [03-SYSTEM-ARCHITECTURE.md](03-SYSTEM-ARCHITECTURE.md).
- **New pieces:** `src/live/` (frontend), `app/live/` + `app/api/live_events.py` (API),
  `workers/live_tasks.py` + `live_worker` compose service, `live_*` tables, bucket
  `pharma-ci-live`, shared `live_media` volume. Everything else is reuse.

---

## 5. Data model (summary)

New `live_*` tables (full DDL in [04-DATA-MODEL.md](04-DATA-MODEL.md)). Two platform rules honored:
`articles` is a TimescaleDB hypertable ⇒ any `article_id` is a **logical link, no FK**; feed keys
FK to `therapy_areas.key`.

| Table | Holds |
|---|---|
| `live_events` | the scheduled event: title, company/ticker, type, `feed_keys[]`, `starts_at`+tz, webcast URL, status, `config`, `embargo_at`, `catalyst_id`, `article_id` |
| `live_sessions` | one capture run: status, timings, `last_seq`, audio/video keys, stats |
| `live_audio_chunks` | per-chunk bookkeeping (idempotent accept, hole detection) |
| `live_transcript_segments` | transcript text with timestamps; `source` = `live`\|`final`, speaker, section |
| `live_slides` | captured slides: `phash`, MinIO key, starred/hidden, caption, trigger |
| `live_markers` | analyst timestamps: `qa_start` \| `star` \| `note` |
| `live_artifacts` | **the structured output** (versioned): exec_summary, sections, qa_pairs, metrics, highlights, speakers, `full_md` |
| `live_ship_log` | ship/reship/unship audit → `article_id` |

**Read model:** an `EventCaptureSidecar` (mirrors the CT.gov `TrialChangeSidecar`) is built at
feed-read time from `live_events` + final `live_artifacts` + visible slides — no new table.

**Small additions to existing code:** `EVENT_WEIGHT` gets `earnings_call:80` etc.
(`app/materiality.py`); `_EVENT_TYPE_TO_TEMPLATE_ID` maps earnings/conference to the existing
`TEMPLATES/earnings-call.md` / `conference-news.md`; `content_type='event_capture'`; config keys
(`s3_bucket_live`, `live_media_dir`, ASR/engine settings); one `ai_model_configs` profile
`event_structuring` (default `gemini:gemini-2.5-flash`); Celery queue `live`.

---

## 6. Transcription + structuring (Gemini-first)

**Primary — Gemini whole-file** ([07 §0](07-TRANSCRIPTION-PIPELINE.md)). Automates the proven
manual workflow: after **End**, concat the session audio to one file, upload it (with the captured
slide images) to Gemini via the already-wired `google-genai` SDK, and make **one structured
multimodal call** that returns transcript + speaker-attributed sections + Q&A pairs + metrics +
indication highlights + summary + slide alignment — the `live_artifacts` shape directly. This is
the API equivalent of the app's canvas mode, and it **collapses the separate final-ASR pass and
most of the multi-stage structuring pipeline into one call.**

Why it's the right architecture, not just convenient:
- **Already wired:** `GEMINI_API_KEY` (`app/config.py:47`), `google-genai>=1.0` (`requirements.txt:53`),
  Gemini branch with structured output in `app/llm.py`.
- **Whole-file ⇒ zero chunk seams** → the word-loss worry is gone by construction.
- **No GPU, seconds not minutes** → directly answers "Whisper is slow" (we don't use Whisper for
  the deliverable).
- Long sessions (>~90 min) split into 2–3 **generously overlapping large windows** + deterministic
  merge — still no small-chunk boundaries.

**Model:** `event_structuring` profile, default `gemini-2.5-flash`, `gemini-2.5-pro` for the
hardest calls; swappable per call in AI Settings (no restart).

**Cost & caveats (honest):** metered **API** (not the Gemini app subscription — the backend can't
drive the personal app; same lesson as the Anthropic-subscription finding), **≈ $0.10–0.50 per
1-hour call** — verify current Gemini audio pricing at build. Post-call cloud dependency only: an
internet outage *delays* processing, never loses data (audio recorded locally first). Audio egress
to Google is fine for public earnings webcasts; for `medical_congress`/embargoed events route to
the local fallback so audio never leaves the box.

**Fallback / offline / no-egress — local Whisper** ([07 §1–3](07-TRANSCRIPTION-PIPELINE.md)):
`faster-whisper` int8 on CPU (`small.en` live, `distil-large-v3` final), VAD-endpointed windows,
domain-vocabulary priming from the BC/asset keyword config, LLM-based speaker attribution, and the
S1–S9 structuring stages ([08](08-STRUCTURING-LLM-PIPELINE.md)) that Gemini otherwise does in one
shot. **Groq `whisper-large-v3-turbo`** (~$0.03/call, still Whisper, ~200× realtime) is the
"fast-cloud-but-low-egress-cost" middle option for the final transcript.

**Optional live pane (toggle Q-LIVE):** during the call, the local `small.en` model can produce a
follow-along transcript on the left (≤12 s lag; the lag is set by the 5 s chunking + poll, not the
model, so CPU is fine). Or drop it and show only the slide reel + audio meter. The shipped
transcript always comes from Gemini.

### 6a. UI-driven model & provider switching (authoritative: [17-MODEL-PROVIDER-SWITCHING.md](17-MODEL-PROVIDER-SWITCHING.md))

From the Settings UI the operator switches, per role, which provider+model runs — Gemini, local
Whisper, OpenAI, Groq, DeepSeek, Anthropic, Ollama — with API keys, fallbacks, per-event overrides,
test-connection, and cost all in the UI. Split by modality: the **TEXT** roles (`event_structuring`,
`event_exec_summary`) reuse the existing `ai_model_configs` table + AI-Settings screen (buildable
now, no live substrate); the **AUDIO** transcription engine gets a new `transcription_configs`
registry + a `LiveTranscriptionSettings` tab. **Default primary transcription engine =
`gemini`** (`config.py live_asr_engine="gemini"`); `faster_whisper` is the terminal fallback and is
force-selected for `medical_congress`/embargoed/offline events (derived from `event_type`/
`embargo_at`). Everything resolves per call — no restart. Full spec, DDL, endpoints, the
`LIVE_ARTIFACT_SCHEMA`, and the decisions log: **17**. Build order + acceptance: **18**.

---

## 7. The capture studio (browser)

Runs in Chrome/Edge on Windows (`src/live/capture/`). Design rule: **after Start, capture survives
an untouched hour** — every fallible piece has a fallback and a visible health LED. Full detail:
[06-CAPTURE-PIPELINE.md](06-CAPTURE-PIPELINE.md).

- **Acquire:** `getDisplayMedia` — share the **webcast tab** (with tab audio, cleanest) or the
  **entire screen + system audio** (for Zoom/Webex desktop apps). Pre-flight requires the audio
  meter to move and an ASR probe to pass before the Start button arms (kills the silent-capture
  failure).
- **Audio:** one continuous `MediaRecorder` (opus, 5 s timeslice) → serial uploader with backoff →
  IndexedDB ring buffer (survives reloads, resumable) + a belt-and-braces full-audio local copy
  (~15 MB/h) for network-death recovery.
- **Slides:** the display video is sampled at 1 fps, hashed (64-bit dHash); a **stable** change
  (≥2 s) triggers a full-resolution JPEG capture. Guards: near-dup suppression, motion mode (for
  embedded video), rate cap, and a manual **📸 Capture** backstop. This is the right-hand **recall
  reel** — a scrollable, timestamped slide history you can browse mid-call.
- **Markers:** **Mark Q&A** stamps the prepared→Q&A boundary; notes and ⭐ stars are timestamped.
- **Resilience:** page reload / brief offline / permission loss all recover without audio loss
  ([03 §6](03-SYSTEM-ARCHITECTURE.md)).

---

## 8. SHIP — the bridge into the feed

The moment the extension earns its place: a shipped call behaves **exactly like a native feed
item** for every consumer (filters, date range, dedup, alerts, audit, CI Skill). Full contract:
[09-SHIP-INTEGRATION.md](09-SHIP-INTEGRATION.md).

1. **Insert `articles` row** — `content_type='event_capture'`, `event_date=` the call time (what
   the feed sorts and the From/To filter window on), `cleaned_text=` the artifact markdown, a
   stable unique URL `https://<host>/live/e/{event_id}` (dedup-safe + re-ship-idempotent),
   `source_tier=1`, publisher "CI Scientists Live".
2. **Attach feeds** via `attach_article_to_feeds(routing_basis='manual')` (existing helper,
   FK-safe, ON CONFLICT) + `live_ship_log` + link back on `live_events`.
3. **Enrich through the existing pipeline** with a new `manual_ship=True` kwarg on `enrich_article`
   that **bypasses the LLM relevance gate** (the OncLive lesson — our curated artifact must never
   be `filtered_out`; the `is_trusted_kol_publisher` carve-out at `enrich_tasks.py:209-229` is the
   precedent) and applies `analysis_overrides` (our superior headline/summary/so-what/companies).
   Everything else runs untouched: materiality, entities, membership PROMOTE, embedding, auto-alert.
4. **Dedup makes us the primary** — the artifact gets a bge-m3 embedding, so tomorrow's
   third-party transcript/PR of the same call clusters **into** our first-party item.
5. **Sidecar renders inline** — clone `_trial_change_sidecars_for_page` (`app/api/feed.py:243`):
   `EventCaptureSidecar` (hero slide, slide count, top Q&A, metrics) on the feed card and the full
   panel (slide carousel, Q&A accordion, metrics table) on the article page.
6. **Client .docx works day one** — map earnings/conference event types to the existing
   `TEMPLATES/earnings-call.md` / `conference-news.md`; "Run CI Skill" produces the branded doc
   with no skill-runtime changes.

Re-ship updates the same article (no duplicate); unship is an admin-gated `filtered_out`.

---

## 9. Frontend

New `src/live/` under the existing no-router `appMode` pattern; Tailwind + lucide + motion, dark
mode, matching `src/news/` conventions. Full spec: [10-FRONTEND-SPEC.md](10-FRONTEND-SPEC.md).

- **Entry:** a **CI Scientists Live** top-nav tab (`TopNav.tsx:91`, after Workflow, RBAC-gated by
  `canViewSection('liveevents')`) + a contextual 🎥 button in the feed header.
- **Screens:** Calendar (+ New Event modal) → Event/Pre-flight → **Studio** (transcript left,
  recall reel right, status bar) → Processing → Review & edit (tabs, Q&A editor, slide gallery,
  per-stage regenerate) → Ship dialog.
- **Feed integration:** `🎥 Event capture` badge + `EventCaptureInline` on cards +
  `EventCapturePanel` on the article page (visual sibling of `TrialChangeDiff.tsx`).

---

## 10. Scheduling & calendar

[11-SCHEDULING-CALENDAR.md](11-SCHEDULING-CALENDAR.md). `live_events` owns capture operations;
every event **syncs a `catalysts` row** so scheduled captures appear on the existing catalyst
calendar and `.ics` subscriptions — no rival calendar system. Times stored UTC + display timezone
(defaults Asia/Kolkata; ET/London/etc in the picker). No automatic go-live (a human shares the
screen). NotificationBell gains "starts in 15 min" and "artifact ready" notices.

---

## 11. Deployment, ops, cost

[12-DEPLOYMENT-OPS.md](12-DEPLOYMENT-OPS.md). Staging worktree (port 8001) → promote (merge → main
→ `Start-Production.ps1`), unchanged.

- **New:** `live_worker` compose service (orchestrates finalize + Gemini calls; hosts the local
  Whisper fallback, `--max-tasks-per-child=0` to keep a model warm), `live_media` + `whisper_models`
  volumes, `ffmpeg` in the Dockerfile, deps (`faster-whisper`, `silero-vad`, `Pillow`), bucket
  `pharma-ci-live`, two init-chain scripts.
- **Keys:** primary path uses the existing `GEMINI_API_KEY` (no new key); local fallback needs none.
- **Cost per 1-hour call:** ≈ **$0.10–0.50** (Gemini Flash→Pro) or **$0** on the local fallback;
  media ≈ 40 MB/call (slides + opus audio; video off by default).
- **Disk safety (the 81-GB lesson):** Go-Live disk gate + daily `live_janitor` retention +
  budget alert at 80 %.
- **Tunnel:** all studio traffic is standard HTTPS (no WS config); named tunnel recommended so
  event links stay stable.
- **Known risk:** Seqrite EDR can block Docker/WSL on this box (platform-wide, not Live-specific) —
  documented workaround pointer.

---

## 12. Build phases

Full checklists + exit demos: [13-ROADMAP-PHASES.md](13-ROADMAP-PHASES.md). **Build order and
machine-checkable acceptance are authoritative in [18-BUILD-READINESS.md](18-BUILD-READINESS.md)** —
read it before an autonomous build. MVP = Phases 0–2 (~3 working weeks). The **entire live-event
substrate is unbuilt** today, so build bottom-up; the TEXT provider-switching (Phase 0-T, 17 §3) is
independent and can ship first.

| Phase | Goal | Rough size | Exit |
|---|---|---|---|
| **0-T — Text model switching** | 2-3 new `ai_model_configs` profiles + AI-Settings cards | 0.5 d | `/ai-settings` round-trips the new profiles; existing profiles unchanged (18 §5) |
| **0 — Foundation & calendar** | schema (created+wired) + RBAC keys + events CRUD + Live tab + catalyst sync | 2–3 d | init chain creates all `live_*`+`transcription_configs` tables; schedule an event; RBAC-scoped |
| **1 — Capture MVP** | real call captured: audio + (opt) live transcript + slide reel | 4–6 d | replay a call in a tab, Go Live 10 min, kill & resume without audio loss, End → media in MinIO |
| **2 — Structure, review, SHIP** | the shipped feed item | 4–6 d | capture → Gemini processing → edit Q&A → SHIP to BC_HRP → feed item with slides/Q&A + correct date → Run CI Skill .docx |
| **3 — Intelligence & scale** | notifications, congress mode, earnings-calendar auto-propose, diarization, meeting-bot, metrics→catalysts | backlog | prioritized as needed |

**Parallelism:** within a phase, backend and frontend proceed in parallel once the API contract
([05](05-API-CONTRACTS.md)) is frozen — it is, in this folder. SHIP lands last and atomically (it
touches `enrich_tasks.py`; the change is byte-identical when `manual_ship=False`, regression-guarded).

**First PR slicing:** (1) schema + CRUD + calendar; (2) capture studio + (opt) live transcription;
(3) Gemini processing + review; (4) ship + sidecar.

---

## 13. What's genuinely new vs reused

**New build:** browser capture studio (slide detection + audio chunking + resilience), the
`live_worker` (Gemini transcribe-and-structure + local Whisper fallback), the review/edit UI, the
SHIP bridge + sidecar, the calendar.

**Reused as-is:** the feed + filters + date range, enrichment (`enrich_article`), materiality,
entities, semantic dedup (bge-m3, 0.88), the alert engine, the CI-Skill branded-.docx runtime, the
catalyst calendar + `.ics`, MinIO, Celery/Redis, JWT + RBAC, the AI-Settings model-config system,
the trial-change sidecar pattern, the staging→prod deploy scripts. This is why the build is weeks,
not months.

---

## 14. Risks & the questions still open

Full register: [15-RISKS-OPEN-QUESTIONS.md](15-RISKS-OPEN-QUESTIONS.md). Top risks: silent audio
capture (pre-flight gate), disk fill (budget + janitor), browser tab throttling/close
(buffer + resume), ASR mis-transcribing numbers/drug names (domain priming + review), LLM
hallucinating Q&A/metrics (extraction-only prompts + mandatory human review), enrichment regression
from the `manual_ship` change (default-off + regression test).

**Still open (safe defaults in place):** live pane A/B (default A), auto-alert on ship (default
yes), separate exec-summary model (default Gemini-only), which meeting apps carry the calls.

Testing without waiting for a live call — the replay harness (play a recorded earnings webcast in a
tab and drive the Studio): [16-TESTING-PLAN.md](16-TESTING-PLAN.md).

---

## 15. Document index

| Doc | Contents |
|---|---|
| [README.md](README.md) | folder map + glossary + conventions |
| [00-EXECUTIVE-SUMMARY.md](00-EXECUTIVE-SUMMARY.md) | why, journey, success criteria, MVP boundary |
| [01-CURRENT-PLATFORM-AUDIT.md](01-CURRENT-PLATFORM-AUDIT.md) | verified ground truth (file:line) |
| [02-PRODUCT-SPEC.md](02-PRODUCT-SPEC.md) | personas, user stories, screens, acceptance criteria |
| [03-SYSTEM-ARCHITECTURE.md](03-SYSTEM-ARCHITECTURE.md) | components, sequences, failure model, sizing |
| [04-DATA-MODEL.md](04-DATA-MODEL.md) | full `live_*` DDL + relationships |
| [05-API-CONTRACTS.md](05-API-CONTRACTS.md) | every `/live/*` endpoint |
| [06-CAPTURE-PIPELINE.md](06-CAPTURE-PIPELINE.md) | browser capture + slide detection |
| [07-TRANSCRIPTION-PIPELINE.md](07-TRANSCRIPTION-PIPELINE.md) | Gemini whole-file primary + local Whisper fallback |
| [08-STRUCTURING-LLM-PIPELINE.md](08-STRUCTURING-LLM-PIPELINE.md) | structuring stages / regenerate library |
| [09-SHIP-INTEGRATION.md](09-SHIP-INTEGRATION.md) | the bridge into `articles`/feeds/sidecar |
| [10-FRONTEND-SPEC.md](10-FRONTEND-SPEC.md) | routes, components, Studio layout, insertion points |
| [11-SCHEDULING-CALENDAR.md](11-SCHEDULING-CALENDAR.md) | events, timezones, catalyst sync |
| [12-DEPLOYMENT-OPS.md](12-DEPLOYMENT-OPS.md) | compose service, deps, disk/retention, tunnel |
| [13-ROADMAP-PHASES.md](13-ROADMAP-PHASES.md) | phase-by-phase build plan |
| [14-TECH-DECISIONS-ADR.md](14-TECH-DECISIONS-ADR.md) | the 9 decisions (ADR-004 revised for Gemini) |
| [15-RISKS-OPEN-QUESTIONS.md](15-RISKS-OPEN-QUESTIONS.md) | risk register + open questions |
| [16-TESTING-PLAN.md](16-TESTING-PLAN.md) | testing a live pipeline without a live call |
| **[17-MODEL-PROVIDER-SWITCHING.md](17-MODEL-PROVIDER-SWITCHING.md)** | **UI-driven model/engine switching — AUTHORITATIVE for the model layer** |
| **[18-BUILD-READINESS.md](18-BUILD-READINESS.md)** | **AUTHORITATIVE build order, machine-checkable acceptance, verified-gap fixes, human gates — read before an autonomous build** |

---

## 16. Immediate next step

Say the word and I'll start building on a staging worktree, following the order in
[18-BUILD-READINESS.md](18-BUILD-READINESS.md): **Phase 0-T** (text model switching — independent,
half a day) and **Phase 0** (the `live_*` + `transcription_configs` schema created and wired, RBAC
keys, events/calendar API, and the **CI Scientists Live** tab). The plan has been hardened by a
multi-agent design + adversarial-verify pass so a hands-off `/loop` can build it: 17 fixes the
model/engine layer, 18 gives per-phase acceptance gates, and the confirmed contradictions have been
reconciled. The only input that would change Phase 1 is the **live-pane toggle (Q-LIVE)**;
everything else has a working default the loop won't stall on.

# 03 — System Architecture

## 1. Component overview

```
┌─────────────────────────── Browser (Chrome/Edge; Electron shell also works) ───────────────────────────┐
│  Live Events UI (src/live/)                                                                             │
│  ├─ Calendar / Event CRUD                                                                               │
│  ├─ STUDIO                                                                                              │
│  │   ├─ getDisplayMedia(tab|screen, audio) ──► MediaRecorder (opus, 5s timeslice)                       │
│  │   ├─ SlideDetector (canvas 1fps → dHash → stability) ──► JPEG capture                                │
│  │   └─ Upload/poll client (IndexedDB ring buffer, seq numbers, retry/backoff)                          │
│  └─ Review & Ship UI                                                                                    │
└───────────────┬──────────────────────────────────────────────────────────────────────────────────────--┘
                │ HTTPS via Cloudflare tunnel (same origin as the rest of the app, port 8000)
                ▼
┌─ api (FastAPI, existing container) ─────────────────────────────────────────────────────────────────┐
│  /live/* routers (events CRUD, session lifecycle, chunk & slide upload, segment poll,               │
│  artifact CRUD, ship, media proxy)                                                                  │
│  ├─ writes chunks → live_media volume;  slides/audio/artifacts → MinIO pharma-ci-live               │
│  ├─ writes rows → Postgres live_* tables                                                            │
│  └─ enqueues Celery tasks on queue "live"                                                           │
└───────┬─────────────────────────────────────────────┬───────────────────────────────────────────────┘
        │                                             │
        ▼                                             ▼
┌─ live_worker (NEW compose service) ────────┐   ┌─ existing infra ───────────────────────────────┐
│  Celery -Q live, concurrency 2             │   │ postgres (live_* + articles…)                  │
│  ├─ session_transcriber loop (per session):│   │ redis (broker; session runtime state)          │
│  │   drain chunk buffer in order → ffmpeg  │   │ minio  (bucket pharma-ci-live)                 │
│  │   decode → VAD → faster-whisper (warm)  │   │ ollama (embeddings bge-m3; optional LLM)       │
│  │   → live_transcript_segments            │   │ celery enrich queue (reused at SHIP)           │
│  ├─ process_event pipeline (post-call):    │   └────────────────────────────────────────────────┘
│  │   concat audio → final ASR pass →       │
│  │   LLM structuring stages → live_artifacts│
│  └─ janitor (retention/disk budget)        │
└────────────────────────────────────────────┘
```

New pieces: `src/live/` (frontend), `pharma_ci/app/live/` + `app/api/live_events.py` (API),
`workers/live_tasks.py` + `live_worker` service (compute), `live_*` tables, bucket
`pharma-ci-live`, shared volume `live_media`. Everything else is reuse.

## 2. Transport decision (why no WebSocket)

The backend has **zero** WS/SSE today (01-audit §8) and sits behind a Cloudflare tunnel. The live
loop needs ~1 upload per 5 s and ~1 poll per 2–3 s — trivially served by plain HTTP:

- **Up:** `POST /live/sessions/{sid}/chunks` (opus blob, `seq` header) every 5 s (~20–40 KB);
  `POST /live/sessions/{sid}/slides` on slide change (~200–400 KB JPEG).
- **Down:** `GET /live/sessions/{sid}/segments?after=<cursor>` every 2.5 s returns new transcript
  segments + session health.

Latency cost of polling ≤ 2.5 s inside a 12 s budget. Resilient to tunnel hiccups (each request
independent, client retries with backoff from its IndexedDB buffer). WS remains a Phase-3 upgrade
(ADR-002).

## 3. Sequence — live capture

```
Analyst          Browser Studio                 api                     live_worker
  │ Go Live           │                          │                          │
  │──────────────────▶│ POST /live/events/{id}/sessions ──────────────────▶ │
  │                   │ ◀─ {session_id}          │── enqueue session_transcriber(sid) ──▶ (loads model,
  │                   │                          │                              subscribes chunk buffer)
  │  share screen     │ MediaRecorder starts     │                          │
  │                   │ every 5s: POST chunk(seq n) ─▶ append live_media/…/chunks/n.webm
  │                   │                          │   LPUSH live:sid:chunks n│
  │                   │                          │                          │─ BRPOP chunk n → decode
  │                   │                          │                          │  → VAD → whisper → INSERT
  │                   │                          │                          │  live_transcript_segments
  │                   │ every 2.5s: GET /segments?after=cursor ─▶ rows ─────┤
  │                   │ (render left pane)       │                          │
  │  slide changes    │ detector fires: POST /slides (ts, phash, jpeg) ─▶ MinIO + INSERT live_slides
  │  Mark Q&A / note  │ POST /markers            │                          │
  │  End              │ POST /sessions/{sid}/end ─▶ mark closed ─ enqueue process_event ─▶ post pipeline
```

## 4. Sequence — post-processing & ship

```
process_event(event_id)  [queue live, time-limit override ~2h soft]
  PRIMARY (engine=gemini, 07 §0):
  1 concat chunks → audio.webm → MinIO (audio/)                            [step: finalize_audio]
  2 Gemini whole-file: upload audio.webm + visible slide JPEGs → ONE structured
    multimodal call → transcript(source='final') + sections + speakers + Q&A
    + metrics + highlights + slide_alignment                              [step: gemini_transcribe_structure]
  4 INSERT live_artifacts (version n, status='draft'), event → 'ready'      [step: artifact]

  FALLBACK (engine=faster_whisper — offline / no-egress / medical_congress):
  2a final ASR pass (distil-large-v3, word timestamps) → 'final' segments   [step: final_asr]
  3a LLM stages S1–S9 (08): sections → speakers → Q&A → metrics → highlights
     → exec summary → assemble markdown                                     [steps: structure_*]

SHIP (POST /live/events/{id}/ship, api process, transactional)
  a INSERT articles (content_type='event_capture', event_date, cleaned_text=artifact md,
    url=https://<host>/live/e/{event_id}, source_tier=1, status='processing')
  b attach_article_to_feeds(routing_basis='manual') for chosen feed keys
  c INSERT live_ship_log; UPDATE live_events (article_id, status='shipped')
  d enqueue enrich_article(article_id, manual_ship=True)  → analysis row, materiality,
    entities, membership PROMOTE (may add feeds), processed, embedding → dedup primary
  e feed read now attaches the event_capture sidecar to that article's rows
```

## 5. Session state & ordering

- **Ordering:** chunks carry a client `seq`; api appends to disk and `LPUSH`es seq onto
  `live:{sid}:chunks`. A **single** `session_transcriber` task per session `BRPOP`s and processes
  strictly in seq order (buffering out-of-order arrivals in memory until the gap fills or a 15 s
  gap timeout marks a hole). One consumer per session ⇒ ordered without distributed locks.
- **Runtime state** (Redis hash `live:{sid}:state`): last_seq_seen, last_seq_transcribed, lag_ms,
  asr_model, started_at, alive_at heartbeat. Exposed in the segments-poll response for the health
  LEDs.
- **Resume:** browser reload re-requests the open session; upload resumes at
  `last_seq_seen+1` (client keeps a 60 s ring buffer in IndexedDB); the transcriber loop is
  idempotent per seq (INSERT … ON CONFLICT DO NOTHING on `(session_id, seq)` for chunk bookkeeping).
- **Liveness:** if no chunk arrives for 120 s and the session isn't ended, worker marks it
  `stalled`; the calendar card shows "reconnect" — audio already uploaded is safe.

## 6. Failure model

| Failure | Behavior |
|---|---|
| Poll/upload request fails | client retries w/ exponential backoff; chunks queue in IndexedDB (≥60 s); red LED after 3 misses |
| ASR falls behind realtime | segments lag indicator; worker auto-switches to smaller model if lag > 90 s (config); audio is never dropped — post-pass covers gaps |
| live_worker crash | Celery `acks_late` requeues the loop; it resumes from `last_seq_transcribed` |
| Browser crash mid-call | session survives; rejoin from event card; ≤5 s audio (in-flight chunk) at risk, ring buffer usually covers it |
| Slide detector misfires (video playing in deck) | stability window + per-minute capture cap; manual 📸 always available; extra slides are deletable in review |
| Disk near budget | janitor refuses new sessions with clear error; never silently truncates a running one |
| Tunnel down mid-call | capture continues locally (MediaRecorder keeps recording into buffer); uploads catch up when back; if outage > buffer, post-call "upload recovery" screen lets the analyst submit the locally-downloaded recording file |

The last row implies the client also keeps the full MediaRecorder blob in memory/IndexedDB until
session end **when feasible** (audio-only ≈ 15 MB/h — cheap insurance; enabled by default).

## 7. Sizing (1-hour earnings call, defaults)

| Item | Estimate |
|---|---|
| Audio chunks (opus 24 kbps mono) | ~11 MB |
| Slides (60 changes, 1280×720 JPEG q0.85) | ~15–25 MB |
| Final wav (transient, deleted after ASR) | ~110 MB (16 kHz mono) |
| Optional full video (OFF by default) | 0.5–2 GB |
| DB rows | ~700 segments, ~60 slides, ~10 markers, 1 artifact |
| Live ASR CPU (small/distil model, int8) | fits realtime ×3–8 on a modern 8-core |
| Post-pass ASR (distil-large-v3 int8 CPU) | ~10–20 min for 60 min audio |
| LLM structuring | ~60–100k tokens in / ~20k out across stages |

## 8. Security

All `/live/*` endpoints behind the existing JWT dependency; media proxy
(`GET /live/media/{key}`) checks the session/event's indication against
`get_visible_indications` before streaming from MinIO (bucket is never exposed directly — it's
bound to 127.0.0.1). Upload endpoints validate content-type/size caps (chunk ≤ 1 MB, slide ≤ 2 MB)
and that the session is open and owned by the caller (or admin).

## 9. Explicit non-choices

Separate microservice/app (rejected — one deploy, shared auth/tunnel; ADR-003), WebSockets
(deferred; ADR-002), meeting-bot capture (Phase 3; ADR-001), storing media on the plain
filesystem only (MinIO chosen for parity with alerts/screenshots; ADR-005).

# 14 — Architecture Decision Records

Format: Context → Decision → Consequences → Revisit-when. These are the load-bearing choices;
changing one invalidates specific sections of the other docs (noted per ADR).

---

## ADR-001 — Capture via browser screen-share studio (not a meeting bot, not a desktop app)

**Context.** The analyst already attends calls (webcast in browser, or Zoom/Webex app). Options:
(a) browser `getDisplayMedia` studio; (b) meeting-bot service that joins as a participant
(Recall.ai-style, or self-built headless-Chromium joiner); (c) native desktop capture app.
**Decision.** (a) Browser studio, Chrome/Edge on Windows. Tab-share (with tab audio) preferred,
screen+system-audio for native apps. The analyst is present anyway; zero install; works for ANY
platform that can appear on a screen (webcast players, Zoom, Teams, congress virtual platforms).
**Consequences.** Requires the analyst present + a Chromium browser (06 §6); unattended capture
impossible in MVP. Electron shell usable later with a display-media handler.
**Revisit when** unattended/parallel capture is needed (Phase 3 bot: joins by URL, feeds the same
chunk/slide APIs — the server contract already accommodates it) or if the user meant a
Recall.ai-style bot all along (15-open-questions Q1).

## ADR-002 — Chunked HTTP + short-poll; no WebSocket in v1

**Context.** Live loop needs ~0.2 req/s up + 0.4 req/s down. Backend has zero WS/SSE today
(01-audit §8); everything crosses a Cloudflare tunnel; frontend house style is polling.
**Decision.** `POST` 5 s opus chunks; `GET` segments poll every 2.5 s (05 §2).
**Consequences.** +≤2.5 s display latency (inside the 12 s budget); dead-simple retry semantics;
zero new infra. Slightly chattier than WS (~1.7k req/hr/session — trivial).
**Revisit when** sub-5-s transcript lag or >3 concurrent sessions matter → WS endpoint additive,
same message shapes.

## ADR-003 — Same app, same repo, same deploy (module, not microservice)

**Context.** Could build a separate service/app ("extension platform").
**Decision.** New module inside the existing FastAPI app + one new Celery worker service + new SPA
section. Shares auth/JWT, RBAC, tunnel origin, DB, MinIO, AI-settings, deploy scripts.
**Consequences.** One `docker compose up` still runs everything; SHIP is an in-process function,
not a cross-service API; couples release cadence to the main app (acceptable — same owner).
**Revisit when** a second deployment target (client-hosted capture) appears.

## ADR-004 — Transcription engine — **REVISED 2026-07-06**

> **Superseding decision (2026-07-06):** after Dikshant flagged local Whisper as too slow on the
> GPU-less box and described his proven manual workflow (record whole call → Gemini → structured
> transcript), the **primary engine is now Gemini whole-file** (07 §0). faster-whisper is demoted
> to the offline/no-egress fallback and the optional live-transcript pane. The rest of this ADR
> (the local two-pass design) still governs that fallback path.

**Context.** GPU-less box; cloud streaming ASR is better+easier but metered/keyed; the platform
moved embeddings local after the OpenAI-quota outage (01-audit §10.2) — but that outage was a
*high-volume metered* path (embeddings on every article), whereas call transcription is
*low-volume* (a few calls/day), so a metered API carries far less quota risk. Dikshant's own
efficient practice was Gemini whole-file.
**Decision.** *(Engine/model routing is authoritatively specified in
[17-MODEL-PROVIDER-SWITCHING.md](17-MODEL-PROVIDER-SWITCHING.md); the UI-driven switching layer
supersedes any routing detail here.)*
- **Primary:** Gemini transcribes the whole recorded audio + slides and structures it in one
  multimodal call (17 §4.3/§5). The Gemini transcription engine is selected in the
  `transcription_configs` `primary` role (default `gemini` / `gemini-2.5-flash`); **`gemini` is a
  first-class transcription engine value**, `event_structuring` (default DeepSeek) is the
  separate text profile used on the whisper fallback path. ≈$0.10–0.50/call.
- **Fallback / offline / egress-restricted:** local **faster-whisper** int8 — `small.en` live pane,
  `distil-large-v3`/`large-v3-turbo` final. VAD endpointing (07 §2–3). Also the engine forced for
  `medical_congress`/embargoed/offline events (derived from `event_type`/`embargo_at`, not a flag).
- **Speed-not-egress middle option:** Groq `whisper-large-v3-turbo` (still Whisper, ~200× realtime,
  ~$0.03/call), also selectable in the UI.
- Speakers attributed from operator announcements (Gemini does this inline; local path uses the LLM
  stage 07 §4), not acoustic diarization.
- **Default `settings.live_asr_engine="gemini"`** (NOT `faster_whisper`); per-event override via
  `live_events.config.asr_engine`; full precedence + compliance force-local in 17 §4.2.
**Consequences.** Whole-file primary ⇒ no chunk-boundary word loss (Dikshant's worry gone by
construction), no GPU needed, seconds not minutes, transcription + structuring in one call
(collapses 08). Cost moves from $0 to cents-per-call and adds a post-call cloud dependency (delays,
never loses — audio recorded first). Local fallback preserves the keyless/offline story.
**Revisit when** Gemini audio pricing shifts materially, egress policy tightens (→ local/Groq),
or a GPU arrives (local becomes free-and-fast again, 12 §7).

## ADR-005 — Media in MinIO + shared volume for the hot path

**Context.** Options: filesystem only, Postgres blobs, MinIO. Platform already runs MinIO with
four buckets incl. screenshots and generated .docx (01-audit §1).
**Decision.** Hot 5 s chunks → shared `live_media` volume (+ Redis seq queue); everything durable
→ bucket `pharma-ci-live`; UI access only via authenticated API media proxy (MinIO stays bound to
127.0.0.1).
**Consequences.** Backup story = existing pg + MinIO scripts + one new bucket; retention enforced
by janitor (12 §5); media survives container rebuilds.
**Revisit when** multi-node or object-storage offload (R2/S3) is desired — boto3 path is already
S3-generic.

## ADR-006 — SHIP = first-party article through the existing enrichment, with an explicit manual-ship bypass

**Context.** Alternatives: (a) fake a crawled source and let the pipeline "discover" the
artifact; (b) write `articles` + `article_ai_analysis` fully by hand, skipping enrichment;
(c) run `enrich_article` with a bypass + overrides.
**Decision.** (c). One new kwarg; the relevance gate is bypassed exactly the way
`is_trusted_kol_publisher` already bypasses it (`workers/enrich_tasks.py:209-229`); analysis
overrides carry our superior first-party fields (09 §3).
**Consequences.** Shipped items get entities, materiality, membership PROMOTE, embeddings, alerts
and audit for free and stay byte-identical to organic items for every reader; the OncLive
filtered_out failure mode is structurally impossible; `enrich_tasks.py` gains a small,
default-off code path (regression-tested byte-identical when off).
**Revisit when** ship volume grows enough to want a dedicated enrichment profile per event type.

## ADR-007 — Structure attached as a read-time sidecar, not embedded in the article body alone

**Context.** Slides/Q&A could live only in the markdown body, or in a JSON column on articles
(hypertable — schema-append averse), or in sibling tables attached at read time.
**Decision.** Sibling tables (`live_*`) + `EventCaptureSidecar` attached in `_feed_rows`, cloning
the proven trial-change sidecar (`app/api/feed.py:243-263`); the markdown body remains a complete
plain-text fallback (search, skills, exports all see it).
**Consequences.** Rich rendering without touching the hypertable schema; sidecar hidden = graceful
degradation; congress `embargo_at` gating composes at the same attach point.
**Revisit when** other content types need generic attachments → promote the pattern to a shared
`article_sidecars` abstraction.

## ADR-008 — LLM routing through a new `ai_model_configs` profile (`event_structuring`)

**Context.** Platform rule: model choice lives in the AI Settings table, resolved per call
(01-audit §5); hardcoding models violates house style.
**Decision.** One new profile for bulk structuring stages (default DeepSeek, fallback Ollama);
final-summary stage reads the same profile with an optional `summary_model` override (recommended
Anthropic `claude-haiku-4-5`, premium `claude-opus-4-8`) (08 §2).
**Consequences.** Zero-restart model swaps; cost visibility via existing tokens_used bookkeeping
(`llm_meta`); works fully offline on Ollama at reduced quality.
**Revisit when** per-event-type prompt/model matrices are needed.

## ADR-009 — Operational calendar in `live_events`, market calendar via catalyst sync

**Context.** The platform already exposes a catalyst calendar with `.ics` subscriptions; building
a second user-facing calendar system would fork truth (the Congress plan's explicit warning).
**Decision.** `live_events` owns capture operations; every event syncs a `catalysts` row (11 §4).
**Consequences.** Scheduled captures visible wherever catalysts already are; one more logical-link
column; cancel/update must maintain the sync (SAVEPOINT, best-effort).
**Revisit when** catalyst schema evolves — the sync function is the single seam.

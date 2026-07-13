# 00 — Executive Summary

## Problem

Earnings calls, investor conferences and congress sessions are the **highest-density CI moments**
of the quarter — guidance changes, pipeline milestones, competitive commentary and analyst Q&A all
land in a single hour. Today the platform only sees them **second-hand and late**: a press release
at market open, trade-press write-ups hours later, a transcript (Motley Fool / company IR) the next
day — each ingested as a separate article, none carrying the slides, and none structured as
prepared-remarks + Q&A. The analyst who actually listens to the call takes screenshots and notes by
hand and has no way to turn that hour into a feed item or a client deliverable.

## Solution

**CI Scientists Live** — an event-capture extension reachable from a button in the production UI:

1. **Schedule** — a calendar of upcoming events, each tagged to one or more of the tracked
   indications (MASH, AUD, ALD, BC_HRP today) with date/time/timezone and webcast link.
2. **Capture** — at call time the analyst shares the webcast tab/screen in the Studio. The
   browser detects **slide changes** and uploads a screenshot of each (right pane — the recall
   reel), while 5-second audio chunks stream to a local Whisper worker that returns a **live
   transcript** (left pane). One tap marks where **Q&A starts**; notes and starred slides are
   timestamped markers.
3. **Structure** — after the call, a second, higher-quality transcription pass runs, then an LLM
   pipeline produces: speaker-attributed transcript, prepared-remarks sections, **structured Q&A
   pairs** (asker + firm → answer), extracted metrics/guidance, indication-relevant highlights and
   an executive summary — all editable in a review screen.
4. **SHIP** — one click publishes a first-party article into the selected indication feed(s).
   Slides + Q&A render inline on the feed item (same pattern as CT.gov trial-change sidecars).
   Semantic dedup makes tomorrow's third-party coverage cluster *into* our item instead of
   duplicating it. The existing **Run CI Skill** button then produces the client-ready branded
   .docx — the `TEMPLATES/earnings-call.md` template already exists for exactly this.

## Why it fits this platform unusually well

| Need | Already exists (verified — see 01-audit) |
|---|---|
| Feeds per indication | `therapy_areas` registry + `article_feeds` membership plane |
| A way to attach rich structure to a feed item | Trial-change sidecar (`FeedNewsItem.trial_change`, `pharma_ci/app/api/feed.py:243`) |
| Correct dating/sorting of a shipped item | `_EVENT_DATE = coalesce(event_date, published_at)` (`feed.py:40`) + the From/To date filter |
| Enrichment, materiality, entities, alerts | `enrich_article()` pipeline (`workers/enrich_tasks.py:181`) |
| Duplicate collapse across publishers | pgvector + Ollama bge-m3, threshold 0.88 (`app/dedup.py`) |
| Client-ready output | Alert templates incl. `earnings-call.md` + skills .docx runtime |
| Async compute | Celery + Redis, 6 queues; we add a 7th (`live`) |
| Object storage for media | MinIO (buckets already include `pharma-ci-screenshots`); we add `pharma-ci-live` |
| Auth/RBAC for a new section | JWT + `canViewSection()` gating |
| Event calendar surface | Catalyst calendar with `.ics` export (earnings/conference catalyst types exist) |

**Transcription engine (revised 2026-07-06):** the **primary** path is **Gemini whole-file** —
automating Dikshant's proven manual workflow (record the call → hand the audio to Gemini → get a
structured transcript). One multimodal Gemini call ingests the whole recording + captured slides
and returns transcript + Q&A + metrics + summary together, so it also **replaces most of the
structuring pipeline**. Gemini is already wired into the platform (`GEMINI_API_KEY`, `google-genai`
SDK). Local **faster-whisper** stays as the keyless offline / no-egress fallback and the optional
live-transcript pane. See 07 §0 + ADR-004 (revised). This removes the chunk-boundary word-loss
concern entirely (whole-file = no seams) and needs no GPU.

**Genuinely new build:** browser capture studio (slide-change detection + audio chunking), the
Gemini transcribe-and-structure worker (+ local Whisper fallback), the review/edit UI, and the
SHIP bridge.

## What SHIP means concretely

A shipped call becomes a normal `articles` row (`content_type="event_capture"`, `event_date` = call
time, full structured text as `cleaned_text`) that flows through the **existing** enrichment with
one addition: a manual-ship bypass of the LLM relevance gate (the OncLive lesson — our own curated
artifact must never be `filtered_out` by the safety-net prompt; the `is_trusted_kol_publisher`
carve-out at `workers/enrich_tasks.py:209-221` is the precedent). Slides/Q&A live in `live_*`
tables and attach at feed-read time as an `event_capture` sidecar.

## Success criteria

| Metric | Target |
|---|---|
| Time from call end → shipped feed item | **< 30 min** (< 15 min once post-pass model tuned) |
| Live transcript lag behind speech | ≤ 12 s |
| Slide capture recall (real slide changes captured) | ≥ 95 % (plus manual-capture button as backstop) |
| Analyst edit time before ship | ≤ 10 min |
| Zero data loss on browser/network hiccup | chunk buffer + resumable session |
| Cost per 1-hour call | ≈ **$0.10–0.50** (Gemini whole-file transcribe+structure, Flash→Pro); $0 if run on the local Whisper fallback |

## MVP boundary

**In (Phases 0–2, ~3 working weeks):** calendar CRUD + Live Events tab, Studio capture
(tab/screen + system audio), live chunked transcription, slide detection + recall reel, Q&A
marker, post-pass transcript, LLM structuring, review/edit, SHIP with sidecar rendering, retention
janitor.

**Out (Phase 3+):** meeting-bot auto-join (Zoom/Teams native), perfect diarization, auto-import of
earnings calendars, email/Slack "event ready" notifications, multi-language, concurrent
multi-event capture UX, congress multi-session mode. Each is designed-for (see 13-roadmap) but not
built in MVP.

## Cost & footprint

Runs on the existing Windows prod box: one new compose service (`live_worker` — orchestrates
capture finalize + Gemini calls; hosts the local Whisper fallback, ~1–2 GB RAM only when that
fallback is used), one new MinIO bucket, ~40 MB media per 1-hour call under default retention
(slides + opus audio; full-video recording off by default). The primary path uses the existing
`GEMINI_API_KEY` (no new key); the local fallback needs no key at all.

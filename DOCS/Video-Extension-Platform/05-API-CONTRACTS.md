# 05 — API Contracts

All endpoints live under the existing FastAPI app (`app/main.py`), router file
`pharma_ci/app/api/live_events.py` with `APIRouter(prefix="/live", tags=["live"])`, registered in
`main.py` beside the other routers. **Every endpoint requires the standard JWT Bearer**
(`Depends(get_current_user)`); event visibility is filtered by the caller's
`get_visible_indications`. Frontend adds matching typed wrappers in `src/live/api.ts`
(same style as `src/news/api.ts`).

Conventions: JSON in/out unless noted; errors use FastAPI HTTPException shape
`{"detail": "..."}`; timestamps ISO-8601 with offset; ids are UUID strings.

---

## 1. Events (calendar CRUD)

### `GET /live/events?from=2026-07-01&to=2026-08-01&feed_key=BC_HRP&status=scheduled`
List for calendar/list views. All params optional; date window applies to `starts_at`.
```json
{ "items": [ {
    "id": "5f0c…", "title": "AstraZeneca Q2 2026 Earnings Call",
    "company": "AstraZeneca", "ticker": "AZN",
    "event_type": "earnings_call", "feed_keys": ["BC_HRP"],
    "starts_at": "2026-07-29T11:30:00Z", "timezone": "Asia/Kolkata",
    "starts_at_local": "2026-07-29T17:00:00+05:30",
    "duration_min": 60, "webcast_url": "https://…", "notes": null,
    "status": "scheduled", "embargo_at": null,
    "article_id": null, "active_session_id": null,
    "created_by": "…", "created_at": "…", "updated_at": "…"
} ], "total": 12 }
```

### `POST /live/events`   (perm `live.manage`)
```json
{ "title": "AstraZeneca Q2 2026 Earnings Call", "company": "AstraZeneca", "ticker": "AZN",
  "event_type": "earnings_call", "feed_keys": ["BC_HRP"],
  "starts_at_local": "2026-07-29T17:00:00", "timezone": "Asia/Kolkata",
  "duration_min": 60, "webcast_url": "https://…", "notes": "focus: Enhertu franchise",
  "config": {"keep_video": false, "slide_capture": true} }
```
→ `201` full event object. Validations: `feed_keys ⊆` caller-visible enabled `therapy_areas`;
`starts_at_local+timezone` → UTC; `event_type` in enum. Side effect: catalyst upsert (04 §6).

### `GET /live/events/{id}` → event + latest session summary + latest artifact meta.
### `PATCH /live/events/{id}` (perm `live.manage`) — partial update; forbidden when `shipped` except `notes`.
### `POST /live/events/{id}/cancel` (perm `live.manage`) → status `cancelled`, catalyst marked superseded.
### `DELETE /live/events/{id}` (admin) — only when never shipped; cascades sessions/media.

## 2. Session lifecycle

### `POST /live/events/{id}/sessions`  — **Go Live**
Reuses an open session if one exists (resume), else creates.
```json
→ 201 { "session_id": "9a1e…", "event_id": "5f0c…", "resume": false,
        "next_seq": 0, "poll_after": null,
        "asr": {"engine": "faster_whisper", "model": "small.en", "warm": false} }
```
Side effect: enqueue `session_transcriber(session_id)` on queue `live` (idempotent — one loop per
session guarded by a Redis `SETNX live:{sid}:loop` lock).

### `POST /live/sessions/{sid}/preflight`
Body `{ "audio_probe": <base64 2s opus> }` → transcribes the probe with the live model:
`{ "asr_ok": true, "text": "testing one two", "rtt_ms": 1450 }` — drives pre-flight LEDs (02 §4-B).

### `POST /live/sessions/{sid}/chunks`   (binary body `audio/webm`, ≤ 1 MB)
Headers: `X-Seq: 17`, `X-Client-Ts: 85000` (ms since capture start).
Idempotent: replays of an accepted seq → `200 {"accepted": true, "dup": true}`.
```json
→ 200 { "accepted": true, "next_seq": 18 }
```
Errors: `409 session_closed`, `413 too_large`, `422 seq_gap_too_large` (client should resync via
GET session).

### `POST /live/sessions/{sid}/slides`   (multipart: `image` jpeg ≤ 2 MB + fields)
Fields: `ts_ms`, `phash`, `trigger` (`auto|manual`), `width`, `height`.
Server near-dup guard: if hamming(phash, any of last 5 slides) ≤ 4 → `200 {"stored": false,
"reason": "near_duplicate"}`. Else stores to MinIO + row →
`201 { "stored": true, "slide": {"id": "…", "idx": 42, "ts_ms": 2712000, "url": "/live/media/…thumb…"} }`

### `POST /live/sessions/{sid}/markers`
`{ "kind": "qa_start" | "star" | "note", "ts_ms": 2712000, "body": "CFO dodged margin question" }`
→ `201` marker. `qa_start` is singular — a second call moves it.

### `GET /live/sessions/{sid}/segments?after=live:127&include=slides,health`
**The 2.5 s poll.** `after` is an opaque cursor `source:idx`.
```json
{ "cursor": "live:141",
  "segments": [ {"idx":128, "t0_ms":2691000, "t1_ms":2696000,
                 "text":"…revenue grew fourteen percent…", "is_final":true, "source":"live"} ],
  "slides_new": [ {"id":"…","idx":42,"ts_ms":2712000,"thumb_url":"/live/media/…"} ],
  "health": { "session_status":"recording", "last_seq":543, "transcribed_seq":540,
              "lag_ms": 8200, "asr_model":"small.en", "disk_ok":true } }
```

### `POST /live/sessions/{sid}/end`
`{ "client_stats": {"chunks_sent": 720, "dropped": 0} }` → session `closed`; enqueues
`process_event`. → `202 { "processing": true }`
### `POST /live/sessions/{sid}/recover` (multipart, `recording` file) — post-hoc upload of the
locally-buffered recording when the network died mid-call (03 §6); replaces missing chunk ranges.

## 3. Processing & artifact

### `GET /live/events/{id}/processing`
```json
{ "state": "running",
  "steps": [ {"name":"finalize_audio","status":"done","ms":8400},
             {"name":"final_asr","status":"running","progress":0.62},
             {"name":"structure_sections","status":"pending"}, … ] }
```
### `POST /live/events/{id}/process` (re)runs the full post pipeline; `?step=structure_qa` reruns
one stage on the existing transcript (used by review-screen Regenerate buttons).

### `GET /live/events/{id}/artifact?version=latest`
Full artifact JSON (04 §2 `live_artifacts` shape + resolved slide URLs + full transcript
segments `source='final'`).

### `PATCH /live/events/{id}/artifact`
Partial edits from the review UI: any of `exec_summary`, `sections`, `qa_pairs`, `metrics`,
`speakers`, `highlights`, plus slide ops `{ "slides": {"star": ["id…"], "hide": ["id…"],
"caption": {"id…": "New caption"} } }`. Draft-only (`409` once final unless `?new_version=true`,
which clones to version n+1).

### `POST /live/events/{id}/artifact/finalize` → `{ "version": 2, "status": "final" }`

## 4. SHIP

### `POST /live/events/{id}/ship`   (perm `live.ship`)
```json
{ "feed_keys": ["BC_HRP"], "headline": "AZN Q2: Enhertu +42%, raises FY guidance",
  "event_type": "earnings_call", "materiality_override": null, "artifact_version": 2 }
```
→ `201 { "article_id": "77b2…", "feed_keys": ["BC_HRP"], "url": "/news?article=77b2…" }`
Semantics in 09-ship (transactional insert + manual enrich). Errors: `409 already_shipped`
(returns existing article_id — idempotent), `412 artifact_not_final`.

### `POST /live/events/{id}/reship` — after new final artifact version; updates the same article
in place (09-ship §8). `POST /live/events/{id}/unship` (admin) — article → `filtered_out`,
event → `ready`, logged.

## 5. Media proxy

### `GET /live/media/{key:path}`
Streams from MinIO bucket `pharma-ci-live` after an authorization check (the key's event →
feed_keys ∩ caller-visible ≠ ∅). Sets long-lived cache headers + ETag (immutable keys). Used for
slide images/thumbs in Studio, review, sidecar and article page. (MinIO is bound to 127.0.0.1 and
must never be exposed via the tunnel directly — 01-audit §1.)

## 6. Config & health

- `GET /live/config` → enums (event types), visible feed keys (`get_visible_indications`), ASR
  engine/model options, disk headroom, defaults — drives the New Event and pre-flight forms.
- `GET /live/health` (admin console card): active sessions, worker heartbeat, queue depth, model
  loaded, media disk usage vs `live_max_disk_gb`.

## 7. Frontend client sketch (`src/live/api.ts`)

```ts
export const liveApi = {
  listEvents, createEvent, getEvent, patchEvent, cancelEvent,
  goLive: (eventId) => post(`/live/events/${eventId}/sessions`),
  preflight, uploadChunk, uploadSlide, addMarker,
  pollSegments: (sid, cursor) => get(`/live/sessions/${sid}/segments?after=${cursor}&include=slides,health`),
  endSession, recoverUpload,
  processing, reprocess, getArtifact, patchArtifact, finalizeArtifact,
  ship, reship, unship, config, health,
};
```
Same auth header injection and error normalization as `src/news/api.ts`.

# 04 — Data Model

> **Model/engine fields are authoritatively specified in [17-MODEL-PROVIDER-SWITCHING.md](17-MODEL-PROVIDER-SWITCHING.md)
> and the artifact JSONB shape in 17 §6; build order in [18-BUILD-READINESS.md](18-BUILD-READINESS.md).
> Where this doc and 17/18 differ, 17/18 win.**

Postgres (same DB). **CREATE a new file** `pharma_ci/scripts/create_live_event_tables.py` (it does
NOT exist yet — mirror the psycopg2 / idempotent-DDL boilerplate of `scripts/create_trial_change_tables.py`),
holding idempotent `CREATE TABLE IF NOT EXISTS` for every table below **plus** the
`transcription_configs` table (17 §4.1). Then **register it in the docker-compose init chain**
(12-DEPLOYMENT §1): insert `python scripts/create_live_event_tables.py &&` after
`create_event_tables.py` (`docker-compose.yml:99`), before `create_orphan_tables.py`/
`create_missing_tables.py` (:103-104), followed by `python scripts/seed_live_defaults.py &&`.
Registering the script in the init chain is an **acceptance criterion** (18 §5) — an unwired script
means the tables are never created and every live endpoint fails with "relation does not exist".
SQLAlchemy models: `pharma_ci/app/models/live_event.py` + `transcription_config.py` (both new).

**Two platform rules honored throughout** (01-audit §3): `articles` is a hypertable ⇒ any
`article_id` here is a **logical link, no FK** (same as `trial_changes.article_id`); feed keys FK
to `therapy_areas.key`.

## 1. ER overview

```
therapy_areas ◄──(feed_keys[] validated in app)── live_events ──1:N── live_sessions
                                                     │  │                │
                                       (logical) article_id             ├─1:N─ live_transcript_segments
                                                     │  │                ├─1:N─ live_slides
        articles ◄───────────(ship creates)─────────┘  │                └─1:N─ live_markers
            ▲                                           ├─1:N─ live_artifacts (versioned)
   article_feeds / article_ai_analysis /               ├─1:N─ live_ship_log
   article_embeddings (existing, via enrich)           └─0:1─ catalysts (logical catalyst_id, §6)
```

## 2. DDL

```sql
CREATE TABLE IF NOT EXISTS live_events (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    title           TEXT        NOT NULL,                 -- "AstraZeneca Q2 2026 Earnings Call"
    company         VARCHAR(256),
    ticker          VARCHAR(16),
    event_type      VARCHAR(32) NOT NULL DEFAULT 'earnings_call',
        -- earnings_call | investor_conference | medical_congress | kol_webinar | rd_day | other
    feed_keys       TEXT[]      NOT NULL,                 -- validated against therapy_areas in app layer
    starts_at       TIMESTAMPTZ NOT NULL,                 -- stored UTC
    timezone        VARCHAR(64) NOT NULL DEFAULT 'Asia/Kolkata',  -- display tz as entered
    duration_min    INTEGER     NOT NULL DEFAULT 60,
    webcast_url     TEXT,
    notes           TEXT,
    status          VARCHAR(16) NOT NULL DEFAULT 'scheduled',
        -- scheduled | live | processing | ready | shipped | cancelled | archived
    config          JSONB       NOT NULL DEFAULT '{}',    -- {keep_video:bool, slide_capture:bool,
                                                          --  asr_model_live:str?, asr_model_final:str?, consent_ack:bool,
                                                          --  asr_engine:str?}  -- per-event transcription-engine override
                                                          --  (one of gemini|openai|groq|faster_whisper; 17 §4.2).
                                                          --  NO force_local key: force-local/no-egress is DERIVED from
                                                          --  event_type=='medical_congress' OR embargo_at IS NOT NULL (17 §4.2 #1).
    embargo_at      TIMESTAMPTZ,                          -- congress alignment; NULL = none
    catalyst_id     UUID,                                 -- logical link to catalysts row (§6)
    article_id      UUID,                                 -- logical link to shipped articles row
    created_by      UUID,                                 -- users.id (logical)
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ix_live_events_starts_at ON live_events (starts_at);
CREATE INDEX IF NOT EXISTS ix_live_events_status    ON live_events (status);

CREATE TABLE IF NOT EXISTS live_sessions (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    event_id        UUID NOT NULL REFERENCES live_events(id) ON DELETE CASCADE,
    status          VARCHAR(16) NOT NULL DEFAULT 'recording',
        -- recording | stalled | closed | transcribing | done | failed
    started_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    ended_at        TIMESTAMPTZ,
    capture_kind    VARCHAR(16),                          -- tab | screen | window
    user_agent      TEXT,
    last_seq        INTEGER NOT NULL DEFAULT -1,          -- highest chunk seq accepted
    audio_key       TEXT,                                 -- MinIO key of finalized audio (post-concat)
    video_key       TEXT,                                 -- MinIO key of optional full recording
    stats           JSONB NOT NULL DEFAULT '{}',          -- {chunks, holes:[], lag_p95_ms, asr_model_live}
    created_by      UUID
);
CREATE INDEX IF NOT EXISTS ix_live_sessions_event ON live_sessions (event_id);

-- chunk bookkeeping: idempotent accept + hole detection (raw bytes live on the shared volume
-- until finalize; row is tiny)
CREATE TABLE IF NOT EXISTS live_audio_chunks (
    session_id      UUID NOT NULL REFERENCES live_sessions(id) ON DELETE CASCADE,
    seq             INTEGER NOT NULL,
    byte_len        INTEGER NOT NULL,
    client_ts_ms    BIGINT,                               -- performance.now()-based capture clock
    received_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    transcribed     BOOLEAN NOT NULL DEFAULT false,
    PRIMARY KEY (session_id, seq)
);

CREATE TABLE IF NOT EXISTS live_transcript_segments (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    session_id      UUID NOT NULL REFERENCES live_sessions(id) ON DELETE CASCADE,
    idx             INTEGER NOT NULL,                     -- monotonically increasing per (session, source)
    t0_ms           INTEGER NOT NULL,                     -- offset from session start
    t1_ms           INTEGER NOT NULL,
    text            TEXT    NOT NULL,
    speaker         VARCHAR(128),                         -- filled by post-pass attribution
    source          VARCHAR(8) NOT NULL DEFAULT 'live',   -- live | final
    is_final        BOOLEAN NOT NULL DEFAULT true,        -- live interim segments may be revised
    section         VARCHAR(24),                          -- prepared | qa | operator (post-pass)
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (session_id, source, idx)
);
CREATE INDEX IF NOT EXISTS ix_live_segments_poll ON live_transcript_segments (session_id, source, idx);

CREATE TABLE IF NOT EXISTS live_slides (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    session_id      UUID NOT NULL REFERENCES live_sessions(id) ON DELETE CASCADE,
    idx             INTEGER NOT NULL,
    ts_ms           INTEGER NOT NULL,                     -- capture time offset
    phash           VARCHAR(24) NOT NULL,                 -- 64-bit dHash hex
    image_key       TEXT NOT NULL,                        -- MinIO: live/{event}/{session}/slides/00042.jpg
    thumb_key       TEXT,
    width           INTEGER, height INTEGER, byte_len INTEGER,
    starred         BOOLEAN NOT NULL DEFAULT false,
    hidden          BOOLEAN NOT NULL DEFAULT false,       -- excluded from artifact/sidecar
    caption         TEXT,                                 -- editable in review; OCR/LLM later
    trigger         VARCHAR(8) NOT NULL DEFAULT 'auto',   -- auto | manual
    UNIQUE (session_id, idx)
);

CREATE TABLE IF NOT EXISTS live_markers (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    session_id      UUID NOT NULL REFERENCES live_sessions(id) ON DELETE CASCADE,
    ts_ms           INTEGER NOT NULL,
    kind            VARCHAR(16) NOT NULL,                 -- qa_start | star | note
    body            TEXT,                                 -- note text
    created_by      UUID,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS live_artifacts (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    event_id        UUID NOT NULL REFERENCES live_events(id) ON DELETE CASCADE,
    version         INTEGER NOT NULL DEFAULT 1,
    status          VARCHAR(12) NOT NULL DEFAULT 'draft', -- draft | final
    -- AUTHORITATIVE artifact field shapes = 17 §6 (LIVE_ARTIFACT_SCHEMA). Canonical time = t_ms
    -- (integer ms offset). NO t_idx / t0_idx anywhere — reconciled with 08. Gemini structured
    -- output and the local S1-S9 output MUST both produce exactly these shapes.
    exec_summary    TEXT,
    sections        JSONB NOT NULL DEFAULT '[]',
        -- [{id, title, kind:'operator'|'prepared'|'qa', t0_ms, t1_ms, body_md, slide_ids:[uuid]}]
    qa_pairs        JSONB NOT NULL DEFAULT '[]',
        -- [{idx, asker, asker_firm, question, answerer, answer, verbatim_quote, topics:[], assets:[], t0_ms}]
    metrics         JSONB NOT NULL DEFAULT '[]',
        -- [{label, value, period, comparison, kind, quote, t_ms}]  guidance/revenue/pipeline milestones
    highlights      JSONB NOT NULL DEFAULT '[]',
        -- indication-relevant callouts: [{feed_key, text, why, asset, t_ms, weight}]
    speakers        JSONB NOT NULL DEFAULT '[]',
        -- [{name, role:'exec'|'analyst'|'operator', org}] discovered on the call
    full_md         TEXT,                                 -- assembled markdown = shipped cleaned_text
    llm_meta        JSONB NOT NULL DEFAULT '{}',          -- models, tokens, durations per stage
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (event_id, version)
);

CREATE TABLE IF NOT EXISTS live_ship_log (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    event_id        UUID NOT NULL REFERENCES live_events(id) ON DELETE CASCADE,
    artifact_id     UUID NOT NULL,
    article_id      UUID NOT NULL,                        -- logical link (hypertable)
    feed_keys       TEXT[] NOT NULL,
    action          VARCHAR(12) NOT NULL DEFAULT 'ship',  -- ship | reship | unship
    shipped_by      UUID,
    shipped_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ix_live_ship_article ON live_ship_log (article_id);
```

## 3. Why chunk bytes are NOT in Postgres/MinIO during the call

Hot path = append a 20–40 KB blob every 5 s: the shared `live_media` volume
(`/app/live_media/{event}/{session}/chunks/{seq}.webm`) is the cheapest durable append; Redis list
carries only seq numbers. On finalize, chunks are concatenated to one `audio.webm`, pushed to
MinIO (`audio_key`), and the chunk files + rows become janitor-deletable. MinIO holds everything
long-lived: slides, thumbs, final audio, optional video, artifact JSON exports.

**MinIO key layout** (bucket `pharma-ci-live`):
```
live/{event_id}/{session_id}/slides/{idx:05}.jpg      (+ thumbs/{idx:05}.jpg)
live/{event_id}/{session_id}/audio.webm               (final concat)
live/{event_id}/{session_id}/recording.webm           (optional video)
live/{event_id}/artifact-v{n}.json                    (frozen artifact snapshot at ship)
```

## 4. Sidecar read model (mirrors TrialChangeSidecar)

No new table — built from `live_events` + final `live_artifacts` + starred/visible `live_slides`
for articles with `content_type='event_capture'`, keyed by `live_events.article_id`
(single query per feed page, clone of `_trial_change_sidecars_for_page`, `app/api/feed.py:243-263`):

```python
class EventCaptureSidecar(BaseModel):           # app/schemas/feed.py addition
    event_id: str
    event_type: str                             # earnings_call | ...
    company: str | None
    occurred_at: str                            # ISO — the call datetime
    slide_count: int
    hero_slide_url: str | None                  # first starred slide via media proxy
    qa_count: int
    top_qa: list[QAPairOut]                     # ≤3, by artifact order
    metrics: list[MetricOut]                    # ≤5
    artifact_version: int

# FeedNewsItem gains:  event_capture: EventCaptureSidecar | None   (alongside trial_change)
```

## 5. Enum & config additions to existing code

| Where | Addition |
|---|---|
| `app/materiality.py` `EVENT_WEIGHT` (:18-53) | `"earnings_call": 80, "investor_conference": 55, "medical_congress": 62, "kol_webinar": 45` (medical_congress aligned with existing `data_presentation`) |
| `app/materiality.py` `derive_content_type` | **`derive_content_type(url)` is URL-only today and returns `news`\|`trial_update`\|`filing`** — it must NOT clobber a ship-set `event_capture`. Add a pass-through so an already-set `content_type='event_capture'` survives enrichment (18 §7). |
| `app/alert_templates.py` `_EVENT_TYPE_TO_TEMPLATE_ID` (:47-57) | Read the exact `id:` from the YAML frontmatter of `TEMPLATES/earnings-call.md` and `TEMPLATES/conference-news.md` (they are **real files**; the map currently uses ids like `FDA`/`Clinical`/`PressRelease`) and add `"earnings_call": <earnings id>`, `"investor_conference"/"medical_congress": <conference id>`. Build step, not a placeholder (18 §7). |
| `app/config.py` | `s3_bucket_live="pharma-ci-live"`, `live_media_dir="/app/live_media"`, **`live_asr_engine="gemini"`** (PRIMARY transcription engine — 17 §12.1; `faster_whisper` is the terminal fallback, NOT the default), `live_asr_model_live="small.en"`, `live_asr_model_final="distil-large-v3"`, `groq_api_key`/`groq_base_url`, `live_max_disk_gb=40`, `live_retention_days=120`, `live_keep_raw_audio=True` (full config list: 17 §11) |
| `ai_model_configs` profiles | 17 §3: `event_structuring` (default `deepseek:deepseek-chat`) + `event_exec_summary` (default `gemini:gemini-2.5-flash`, switchable) + conditional `live_structuring`. Lazy-created on first PUT (mirrors `ai_settings.py:86-89`); a `seed_live_defaults.py` may also seed them. (08 §2 has the structuring detail; 08 §5 is "Determinism/audit".) |
| `transcription_configs` | NEW table for the AUDIO modality — DDL + roles in 17 §4.1, appended to `create_live_event_tables.py`. |
| `workers/celery_app.py` | queue `live` + task routes `workers.live_tasks.* → live`; per-task time-limit overrides for `session_transcriber` / `process_event` (soft 7200 / hard 7500) |

## 6. Catalyst sync (calendar integration)

On event create/update/cancel, upsert a `catalysts` row (`catalyst_type='earnings'` or
`'conference'`, date = `starts_at`, source `live_events`) and store its id in
`live_events.catalyst_id`. This puts scheduled captures on the existing catalyst calendar and
`.ics` export with zero new calendar infrastructure (11-scheduling §4). Logical link only —
mirror the precedence rules in `DOCS/Platform-Architecture/05` (FDA > CT.gov > LLM; a live-event
date is analyst-entered ⇒ confidence 1.0).

## 7. Retention flags

Janitor (12-deployment §5) uses: chunk files (delete after finalize + 7 d), final wav (delete
immediately after final ASR), full video (delete after `live_retention_days` unless starred),
audio.webm + slides (keep `live_retention_days`, then delete unless event shipped — shipped events
keep slides + audio indefinitely by default because the sidecar references them).

# 17 — Model / Provider Switching (UI-driven)

> **AUTHORITATIVE for the entire model & transcription-engine layer.** Where any other doc's
> statement about model routing, engine defaults, profiles, or the artifact schema differs from
> this file, **this file wins** — the others carry a pointer here. Produced 2026-07-06 from a
> grounded multi-agent design pass (3 candidate designs → synthesis → adversarial verification
> against the real code). Verdict: **PLAUSIBLE** — buildable, with the corrections in §12 applied.

The goal (Dikshant's ask): from the Settings UI, choose per role which provider+model runs —
Gemini, a local model, OpenAI, Groq, DeepSeek, Anthropic, Ollama — and switch freely, with API
keys, fallbacks, per-event overrides, test-connection, and cost all in the UI.

---

## 1. The core idea — split by MODALITY, reuse where possible

There are two kinds of switchable role, and they get two mechanisms:

| Kind | Roles | Mechanism | Why |
|---|---|---|---|
| **TEXT** (chat/JSON completions) | `event_structuring`, `event_exec_summary`, (conditional) `live_structuring` | **REUSE** the existing `ai_model_configs` table + `/ai-settings` API + `AiModelsSettings.tsx` — just widen the allowed profile set and add cards | These are ordinary chat calls; the platform already dispatches openai/deepseek/anthropic/gemini/ollama for exactly this (`app/llm.py`). Forking it would be the parallel-system trap. |
| **AUDIO** (whole-file transcription) | `transcription:primary`, `transcription:live` | **NEW** `transcription_configs` table + a first-class engine registry `app/live/transcription.py` + a new `/transcription-settings` API + a new `LiveTranscriptionSettings.tsx` tab | Audio-to-model is a genuinely new modality (Gemini `files.upload`+multimodal, OpenAI `audio.transcriptions`, local faster-whisper) — a different SDK shape that must NOT go through `app/llm.py`. Anthropic/DeepSeek cannot transcribe at all. |

Everything resolves **per call, no worker restart** — matching the platform's existing live-config
discipline (`resolve_profile` reads the DB every call, `app/llm.py:146-172`).

---

## 2. Grounded facts this builds on (verified in the repo)

| Fact | Location |
|---|---|
| `ai_model_configs` table: `profile`(PK,String32), `provider`(String32), `model`(String128), `api_key`(Text,null), `endpoint`(String512,null), `updated_at` | `pharma_ci/app/models/ai_config.py:21-42` |
| Existing profiles: `collation`, `alert`, `scrape`, `embeddings` | `app/llm.py:102-143`, `app/config.py:68-81` |
| `VALID_PROVIDERS = {openai, ollama, anthropic, gemini, deepseek}` (chat); embeddings = {openai, voyage, ollama} | `app/schemas/ai_config.py:9-15` |
| Per-call resolution `resolve_profile()` → `{provider, model, api_key, endpoint}` | `app/llm.py:146-172` |
| Provider dispatch (`_chat`) branches per provider incl. JSON-mode quirks | `app/llm.py:238-327` |
| Blank key → env fallback `_effective_key()`; `"__CLEAR__"` sentinel wipes a stored key | `app/llm.py:174-186`, `app/api/ai_settings.py:33,95-100` |
| `has_api_key` boolean masking (key never returned to UI); lazy row-create on first PUT | `app/api/ai_settings.py:44,86-89` |
| Settings UI = fixed `<ProfileCard>` blocks against a fixed `AiSettings` TS interface (NOT generic) | `src/news/AiModelsSettings.tsx`, `src/news/api.ts:305-332` |
| Settings tab lives in the admin-gated `AdminPanel.tsx`; RBAC key `config.ai_models` | `src/auth/AdminPanel.tsx:34,94-101`, `app/permissions.py:16` |
| **No** test-connection / provider-health helper exists today — net-new | (grep, `app/llm.py`) |
| `ai_config` has **no** JSONB/params column — so `transcription_configs.params` is an *additive* choice, **not** a "mirror" of ai_config | `app/models/ai_config.py:21-42` |

---

## 3. TEXT roles — reuse `ai_model_configs` (buildable NOW, no live substrate needed)

This half stands alone: it needs **no** new tables and **no** live-event infrastructure. It can
ship as its own PR before anything else (see 18-BUILD-READINESS Phase 0-T).

### 3.1 The profiles

| New profile | Default (cost-conscious) | Purpose | Firmness |
|---|---|---|---|
| `event_structuring` | `deepseek` / `deepseek-chat` | bulk JSON structuring stages S1/S3/S4/S5/S6 (08 §2) on the **local-Whisper path**, or per-stage Regenerate | **firm** |
| `event_exec_summary` | `gemini` / `gemini-2.5-flash` (switchable to `anthropic`/`claude-haiku-4-5` for tone) | S7 exec-summary + so-what, as its **own** switchable profile | **firm** |
| `live_structuring` | `ollama` / `gemma3:4b` | OPTIONAL light casing/cleanup for the live pane | **conditional** — only create + wire if the live pane (Q-LIVE = A) actually calls it; otherwise omit (do not ship a dead profile) |

> **Q6 resolution (supersedes 15 §2 Q6).** `event_exec_summary` is a first-class *switchable*
> profile — that is the whole point of the UI. Its **default stays cost-conscious** (Gemini
> flash, matching Q6's "Gemini-only default"), and the operator can switch it to Anthropic Haiku
> or Opus 4.8 in one click when tone quality matters. So the design's "always a separate model"
> and Q6's "cheap by default" are both honored: separate *profile*, cheap *default*.

### 3.2 Exact edits (all additive, no migration)

- `app/schemas/ai_config.py`: `VALID_PROFILES = {"collation","alert","scrape","embeddings",
  "event_structuring","event_exec_summary"}` (+`"live_structuring"` only if built). Add the
  matching `AIProfileRead` fields to `AISettingsRead`.
- `app/llm.py:102` `_profile_defaults()`: add the elif branches returning the §3.1 defaults
  (`api_key=""`, `endpoint=""`).
- `app/api/ai_settings.py`: import `VALID_PROFILES`; change the hardcoded tuple at :73 to
  `if profile not in VALID_PROFILES: raise 404`; add the new `_profile_read(...)` calls in
  `get_ai_settings()`.
- `app/config.py`: add the seed defaults (`live_structuring_provider="deepseek"` etc. — see §11).
- `src/news/api.ts:305-332`: widen `AiProfile.profile` union + `AiSettings` fields +
  `saveAiProfile` param type.
- `src/news/AiModelsSettings.tsx`: add the `<ProfileCard>` blocks (the component is already
  generic **per card**; the *interface* is fixed, so you add fields + cards — you do NOT get them
  for free; this corrects 10 §7's "reads profiles generically" claim). Reuse `MODEL_OPTIONS`
  (already lists claude-opus-4-8/claude-haiku-4-5, deepseek-chat, gemini models).

The callers (`app/live/structuring.py`, a **new** module) invoke the existing helpers verbatim —
`classify_json(system, user, profile="event_structuring", max_tokens=8192)` and
`profile="event_exec_summary"`. No new dispatch code. `classify_json` already returns `{}` on
failure (graceful degradation), so text fallback = the platform's existing behavior; for a hard
secondary, `structuring.py` may retry once against `ollama/gemma3:4b`.

---

## 4. AUDIO modality — `transcription_configs` + engine registry (GATED on the live-event foundation)

> **HARD PREREQUISITE.** Everything in this section requires the live-event substrate to exist
> first: the `live_events`/`live_sessions`/`live_artifacts` tables, their models, the `app/live/`
> package, `workers/live_tasks.py::process_event`, and `pharma_ci/scripts/create_live_event_tables.py`
> **created and wired into the docker-compose init chain**. None of these exist in the repo today
> (verified). The `transcription_configs` DDL is appended to that same **newly-created** script.
> Build order is enforced in 18-BUILD-READINESS. Do **not** "append to create_live_event_tables.py"
> as if it exists — create it (mirror `scripts/create_trial_change_tables.py` boilerplate) and
> register it in `docker-compose.yml` after `create_event_tables.py` (:99), before
> `create_orphan_tables.py`/`create_missing_tables.py` (:103-104), followed by `seed_live_defaults.py`.

### 4.1 `transcription_configs` table (new — DDL goes in `create_live_event_tables.py`)

```sql
CREATE TABLE IF NOT EXISTS transcription_configs (
    role            VARCHAR(32) PRIMARY KEY,        -- 'primary' | 'live'  (app-validated, matches ai_config's Python validation style)
    engine          VARCHAR(32) NOT NULL,           -- 'gemini' | 'openai' | 'groq' | 'faster_whisper'
    model           VARCHAR(128) NOT NULL,          -- 'gemini-2.5-flash' | 'whisper-1' | 'whisper-large-v3-turbo' | 'distil-large-v3' | 'small.en'
    api_key         TEXT,                           -- blank/NULL => env fallback (same semantics as ai_config)
    endpoint        VARCHAR(512),                   -- groq/openai-compatible base_url override
    fallback_engine VARCHAR(32),                    -- engine to try on unavailable/error; terminal faster_whisper always applies
    params          JSONB NOT NULL DEFAULT '{}',    -- {beam_size,compute_type,device,language,max_output_tokens} — additive (ai_config has no such column; not a "mirror")
    updated_at      TIMESTAMPTZ DEFAULT now()
);
```

SQLAlchemy model: `pharma_ci/app/models/transcription_config.py` (new). Lazy seed (no INSERT — the
resolver falls back to env defaults; first PUT creates the row, mirroring `ai_settings.py:86-89`).

`ENGINE_MATRIX = {'primary': {'gemini','openai','groq','faster_whisper'}, 'live': {'faster_whisper'}}`
(live is local-only for MVP; cloud-streaming ASR is a later slot — keep the column open). Validated
in the API (like `ai_settings.py`), not a DB CHECK.

### 4.2 The engine abstraction (`app/live/transcription.py`, new)

```python
class Segment(TypedDict): t0_ms:int; t1_ms:int; text:str; speaker: str | None
class TranscriptionResult(TypedDict):
    segments: list[Segment]; structured: dict | None   # structured != None ONLY for the Gemini engine
    engine:str; model:str; tokens_used:int; cost_usd:float; duration_s:float
class TranscriptionEngine(Protocol):
    name: str
    def is_available(self) -> tuple[bool, str]: ...     # key present / reachable — cheap, no heavy network
    def warm(self) -> None: ...                          # load local model / no-op for cloud (cold-download latency lives HERE, not in a probe)
    def transcribe_file(self, audio_path:str, *, prompt:str='', images:list[str]|None=None, want_structured:bool=False) -> TranscriptionResult: ...
    def probe(self) -> dict: ...                          # {ok,detail,latency_ms,audio_probe} — §8

_ENGINES = {"gemini":GeminiEngine, "openai":OpenAIWhisperEngine, "groq":GroqWhisperEngine, "faster_whisper":FasterWhisperEngine}
```

**Resolver — `resolve_transcription_engine(role, event_config)`** mirrors `resolve_profile`
mechanics (per-call PK SELECT, env fallback, no restart). Precedence, highest first:

1. **Auto-force-local (compliance — cannot be overridden upward):** if the event is
   `event_type == 'medical_congress'` **OR** `embargo_at IS NOT NULL` **OR** `_is_online() == False`
   → engine = `faster_whisper`. *Compliance keys off the EXISTING first-class columns
   `live_events.event_type` and `live_events.embargo_at` (04 §2) — NOT a `force_local` flag (that
   flag exists in no doc/code; do not invent it).* If a force-local rule fires and no local engine
   is installable, the resolver **hard-fails** (raises) rather than degrading upward to cloud — so
   a bug can never cause audio egress on a congress/embargo event.
2. **Explicit per-event override:** `event_config.get('asr_engine')` (the analyst picked an engine
   for this event; key reserved in `live_events.config`, 04 §2 — see the reserved-keys fix in 18).
   Optional `asr_engine`-paired model via `ENGINE_DEFAULT_MODEL` if none pinned.
3. **`transcription_configs` row for the role** (the global default set in the Settings UI).
4. **Env defaults** `_transcription_defaults(role)` from `config.py`.

Model follows engine: never hand a whisper id to Gemini — if the override engine differs and no
model is pinned, use `ENGINE_DEFAULT_MODEL[engine]`.

**Fallback chain — `_fallback_chain(cfg, event_config)`** → ordered, de-duped
`[resolved engine, cfg.fallback_engine (if set), 'faster_whisper']`. `transcribe_file()` iterates:
`is_available()` first (skip unavailable without consuming an error), else call and advance on
exception/timeout/schema-validation-failure. Terminal `faster_whisper` is hardcoded and
**not user-removable** — guarantees the transcript always completes locally.

### 4.3 Engine implementations (SDK call shapes — verified against installed SDKs)

- **GeminiEngine** (`google-genai`, already pinned `requirements.txt:53`): `client.files.upload(...)`
  the audio + slide JPEGs → `Part.from_uri(...)` → `client.models.generate_content(model, contents,
  config=GenerateContentConfig(response_mime_type='application/json', response_schema=LIVE_ARTIFACT_SCHEMA
  when want_structured, max_output_tokens=params.max_output_tokens|32000))`. `want_structured=True`
  is the **primary deliverable** (transcript+structure in one call). >90 min → 2-3 overlapping
  windows + dedup merge. **Response-schema on a multimodal audio call is UNVERIFIED on the pinned
  1.x branch — it is gated by an early smoke test (§8/18); on failure the degrade path is
  response_mime_type='application/json' + schema-as-prompt-text + pydantic-validate + one repair
  retry + fail-visibly (import `from app.llm import _extract_json` — it is module-level, importable,
  no duplication).**
- **OpenAIWhisperEngine** (`openai`, pinned): `client.audio.transcriptions.create(model=model or
  'whisper-1', file=..., prompt=DOMAIN_PROMPT, response_format='verbose_json',
  timestamp_granularities=['segment'])`. `structured=None`.
- **GroqWhisperEngine** (SAME `openai` SDK, `base_url=endpoint or settings.groq_base_url`, key
  `settings.groq_api_key`, model `whisper-large-v3-turbo`). **No new dependency.** `structured=None`.
- **FasterWhisperEngine** (`faster-whisper` — **must be ADDED to `requirements.txt`**; warm
  singleton per worker keyed by `(model,device,compute_type)`, 07 §2): `WhisperModel(...).transcribe(
  audio_path, beam_size=params.beam_size|5, initial_prompt=DOMAIN_PROMPT, word_timestamps=True,
  language=params.language|'en')`. `structured=None`, keyless/local.

When the resolved engine is a whisper engine (`structured is None`), `process_event` runs the TEXT
`event_structuring` stages over the segments; on the Gemini engine it uses `result.structured`
directly. See the `process_event` pseudocode in §5.

---

## 5. `process_event` control flow (engine-identity branch — supersedes 03 §4 / 07 §0 ambiguity)

Dispatch is on **engine identity chosen before the call**, not on a post-hoc `structured==None`
flag. Canonical post-call step name: **`gemini_transcribe_structure`** (fix `03 §4:86`'s
`gemini_structure`).

```
process_event(event_id):                              # workers/live_tasks.py (NEW)
  finalize_audio: concat chunks -> audio.webm -> MinIO
  cfg = resolve_transcription_engine('primary', live_event.config)     # §4.2 precedence
  if cfg.engine == 'gemini':
     res = transcribe_file(audio.webm, role='primary', event_config=..., images=slide_jpegs, want_structured=True)
     write source='final' segments from res.segments; populate live_artifacts from res.structured (§6 mapping)
     ALWAYS run S7 event_exec_summary (classify_json profile='event_exec_summary') for tone
     ALWAYS run S9 slide-alignment (pure code, non-LLM, 08 §3-S9)
     # S1-S6/S8 run only on a review-screen Regenerate
  else:                                                # faster_whisper (offline / no-egress / congress)
     res = transcribe_file(audio.webm, role='primary', event_config=...)   # segments only
     write source='final' segments
     run S1..S9 (08 stage graph) via classify_json(profile='event_structuring') then S7 event_exec_summary
  event -> 'ready'; record res.engine/model/cost_usd + any 'engine_downgrade' in live_artifacts.llm_meta
```

---

## 6. `LIVE_ARTIFACT_SCHEMA` — the authoritative artifact contract (fixes the undefined-schema blocker)

The Gemini structured output and the local S1-S9 output MUST produce the same shape. **Canonical
time representation = `t_ms`** (integer ms offset from session start) everywhere — the whole-file
Gemini path emits ms naturally, and the local path's segments already carry `t0_ms/t1_ms` (04 §2).
Drop every `t_idx`/`t0_idx`/index-based field from 08 (they assumed pre-indexed segments that the
whole-file path doesn't have). This block is the single source of truth for the `live_artifacts`
JSONB columns; 04 §2 and 08 §3 are reconciled to it.

```
sections   : [{id:str, title:str, kind:'operator'|'prepared'|'qa', t0_ms:int, t1_ms:int, body_md:str, slide_ids:[uuid]}]
qa_pairs   : [{idx:int, asker:str, asker_firm:str|null, question:str, answerer:str, answer:str,
               verbatim_quote:str|null, topics:[str], assets:[str], t0_ms:int}]
metrics    : [{label:str, value:str, period:str|null, comparison:str|null,
               kind:'revenue'|'guidance'|'margin'|'pipeline_milestone'|'regulatory'|'other', quote:str, t_ms:int}]
highlights : [{feed_key:str, text:str, why:str, asset:str|null, t_ms:int, weight:int}]   # 1-5
speakers   : [{name:str, role:'exec'|'analyst'|'operator', org:str|null}]
exec_summary : str
full_md    : str          # assembled markdown = shipped cleaned_text (08 §3-S8)
```

`LIVE_ARTIFACT_SCHEMA` is a concrete `google-genai` `Schema` literal defined **in
`app/live/transcription.py`** (where the Gemini multimodal call lives — not `app/llm.py`).
**Gemini-JSON → storage mapping:** `sections/qa_pairs/metrics/highlights/speakers/exec_summary` →
the same-named `live_artifacts` JSONB columns; the transcript array → `live_transcript_segments`
rows with `source='final'` and a synthesized monotonic `idx` (0..N by `t0_ms` order — the
whole-file path invents the index since there are no pre-existing rows); `full_md` assembled by
S8. `transcript_segments` and `slide_alignment` are **NOT** `live_artifacts` columns (segments →
their own table; slide alignment is derived by S9).

---

## 7. Settings UI

**(A) TEXT — extend `src/news/AiModelsSettings.tsx`:** add `<ProfileCard>` blocks for "Live Event —
Structuring", "Live Event — Exec Summary" (+ "Live Pane Cleanup" only if `live_structuring` is
built). Reuse the card verbatim (provider grid, model dropdown+Custom, endpoint, masked key, Save
✓). Add a read-only note pointing operators to where transcription (audio) engines live (tab B).

**(B) AUDIO — new `src/news/LiveTranscriptionSettings.tsx`:** clones the AiModelsSettings visual
grammar, talks to `/transcription-settings`. Two `EngineCard` blocks (`primary`, `live`):
- Engine radio grid (from `data.engines[role]`) with labels/hints + icons
  (Sparkles=gemini, Cpu=openai, Zap=groq, Server=faster_whisper).
- Model dropdown per engine (`TRANSCRIPTION_MODEL_OPTIONS`) + Custom.
- Endpoint field (shown for groq/openai). Masked API-key field (cloud engines only; faster_whisper
  hides it). Fallback dropdown ("If unavailable, fall back to → …", note "Local Whisper is always
  the final safety net"). Advanced params (faster_whisper: compute_type/device/beam_size/language).
- **Test-connection** button → `POST /transcription-settings/{role}/test` on the unsaved form
  values → status pill green/amber/red (§8). **Cost** line from `data.cost_rates[engine]`
  (local = "Free"). Per-event note: "medical_congress and embargo events force Local automatically."

**Tab wiring — `src/auth/AdminPanel.tsx`:** add `'live'` to the tab union (currently
`team|indications|flags|ai|resolution|alerts`, :34); add a "Live Models" nav button after the
`ai` button; add the render branch `tab==='live' ? <LiveTranscriptionSettings/>`; import it.

**RBAC:** both surfaces reuse the existing `config.ai_models` permission (`permissions.py:16`) — no
new settings permission. (The section/feature keys `liveevents`/`live.manage`/`live.ship` gate the
*extension's tab and ship action*, not these Settings screens, and are registered in Phase 0 — see
18.)

---

## 8. Secrets, test-connection, cost, offline

- **Secrets** mirror `ai_config` 1:1: `transcription_configs.api_key` blank/NULL → env via
  `_effective_transcription_key(engine, key)` (gemini→`settings.gemini_api_key`,
  openai→`settings.openai_api_key`, groq→`settings.groq_api_key` **[NEW env]**, faster_whisper→none).
  Write semantics identical (`""` keep, `"__CLEAR__"` wipe, else replace). GET/test **never** return
  the key — only `has_api_key`. Probe error strings are stripped of anything key-shaped.
- **Test-connection / `probe()`:** audio-capable probe per engine using a **deterministically
  generated** silent WAV fixture (16 kHz mono int16, written by the build via the stdlib `wave`
  module — do NOT commit a hand-authored binary; a text loop cannot author a valid RIFF/WAV).
  Gemini probe also exercises `response_schema` (de-risks §6). Cold local-model download is a
  **`warm()`** concern surfaced as an amber "loading model…" state on its own longer budget — it
  must **not** count against the short cloud-probe timeout (else a healthy-but-cold box reads red).
- **Cost:** `COST_RATES_USD_PER_HR` in `transcription.py`, mirrored to the UI via
  `GET /transcription-settings.cost_rates` (gemini-flash≈0.30, gemini-pro≈0.50, whisper-1≈0.36,
  groq-turbo≈0.04, faster_whisper=0.0) — **estimates, carry a "verify pricing at build" comment,
  not promises.** Actual per-call spend written to `live_artifacts.llm_meta`.
- **Offline:** `_is_online()` = a cached (~30 s), short-timeout DNS/TCP check; when offline the
  resolver forces local (precedence #1) and any runtime cloud exception advances the chain to the
  local terminal. A false-negative only downgrades to local (safe), never errors. Because audio is
  recorded to disk first, offline only **delays/localizes** processing — never loses data.

---

## 9. API endpoints

**TEXT — reuse `/ai-settings`, only widen:** `GET /ai-settings` (`ai_settings.py:48`) returns 3
more `AIProfileRead` fields; `PUT /ai-settings/{profile}` (:61) unchanged except the :73 validator
→ `if profile not in VALID_PROFILES`. `api_key` semantics unchanged.

**AUDIO — new router `app/api/transcription_settings.py`** (prefix `/transcription-settings`;
register after `ai_settings.router` at `main.py:131` + import at `main.py:12`; schemas in
`app/schemas/transcription_config.py`):
- `GET /transcription-settings` (read-open, mirrors GET /ai-settings) → `{primary, live, engines,
  cost_rates}`; each role a `TranscriptionRoleRead` with `has_api_key` (key never returned).
- `PUT /transcription-settings/{role}` (`Depends(require_permission("config.ai_models"))`) — role
  in `{primary,live}`; body `{engine, model, endpoint?, fallback_engine?, params?, api_key?}`;
  validate `engine ∈ ENGINE_MATRIX[role]`; upsert; per-call resolve = takes effect next task.
- `POST /transcription-settings/{role}/test` (same permission) — tests **unsaved** edits without
  persisting → `TranscriptionProbeResult`.
- Frontend `src/news/api.ts`: `transcriptionSettings()`, `saveTranscriptionRole(role,body)`,
  `testTranscriptionRole(role,body)` + the TS types.

> **De-conflict with `GET /live/config` (05 §6):** `/live/config` already advertises "ASR
> engine/model options" for the New-Event / pre-flight forms. It must now **source those from the
> transcription registry** (the same `engines`/`cost_rates` data) rather than a separate hardcoded
> list, so the event form and the Settings screen never disagree. The per-event picker writes
> `live_events.config.asr_engine`.

---

## 10. Files created / changed

**Created (new):** `app/models/transcription_config.py`, `app/schemas/transcription_config.py`,
`app/live/transcription.py`, `app/api/transcription_settings.py`, `src/news/LiveTranscriptionSettings.tsx`,
`app/live/structuring.py` (the text-role caller — new, do not treat as pre-existing).
**Changed (existing):** `app/config.py`, `app/schemas/ai_config.py`, `app/llm.py` (`_profile_defaults`
only), `app/api/ai_settings.py`, `app/main.py`, `src/news/api.ts`, `src/news/AiModelsSettings.tsx`,
`src/auth/AdminPanel.tsx`, `workers/live_tasks.py`, `pharma_ci/requirements.txt` (add
`faster-whisper>=1.0`), `pharma_ci/scripts/create_live_event_tables.py` (which is itself
**created** in the foundation phase — the `transcription_configs` DDL is appended there).

---

## 11. Config keys added to `app/config.py`

```python
groq_api_key: str = ""
groq_base_url: str = "https://api.groq.com/openai/v1"
live_asr_engine: str = "gemini"          # PRIMARY transcription engine (see §12 decision — NOT faster_whisper)
live_asr_model_final: str = "distil-large-v3"   # local fallback final-pass model
live_asr_model_live: str = "small.en"           # local live-pane model
live_asr_compute_type: str = "int8"
live_asr_device: str = "cpu"
# text-role seed defaults (feed _profile_defaults)
live_structuring_provider: str = "deepseek"; live_structuring_model: str = "deepseek-chat"
live_exec_summary_provider: str = "gemini";  live_exec_summary_model: str = "gemini-2.5-flash"
live_pane_structuring_provider: str = "ollama"; live_pane_structuring_model: str = "gemma3:4b"
```

---

## 12. Decisions & corrections applied (from the adversarial verify)

1. **`live_asr_engine` default = `gemini`, and `gemini` is a first-class transcription ENGINE**
   (in `transcription_configs`/the registry `{gemini,openai,groq,faster_whisper}`), not merely an
   AsrEngine-registry fallback value. This resolves the doc ambiguity that made two verifiers
   disagree: the older 07 §1.0 registry `{faster_whisper,openai,deepgram}` is the **local/streaming
   fallback family**; the *primary* transcription engine is selected in `transcription_configs`,
   env-seeded by `live_asr_engine="gemini"`. All sites that said `faster_whisper` as the *default*
   (04 §5:206, 07 §6:227, 14 §64, MASTER §185) are corrected to `gemini`, with `faster_whisper` as
   the terminal fallback. **A default of `faster_whisper` would silently skip the cloud deliverable
   — the single most dangerous silent failure for a hands-off loop.**
2. **Compliance force-local keys off existing columns** (`event_type=='medical_congress'` OR
   `embargo_at IS NOT NULL`), **not** a `force_local` flag (that flag is in no doc/code — do not
   invent it). Only `asr_engine` is added to the `live_events.config` reserved-keys comment (04 §2).
3. **`event_exec_summary` default is cost-conscious** (Gemini flash), switchable to Anthropic —
   reconciling Q6 (cheap default) with the design (separate switchable profile).
4. **`live_structuring` is conditional** — build it only if the live pane actually does LLM cleanup;
   otherwise omit to avoid a dead profile.
5. **`params` JSONB is additive, not a "mirror" of ai_config** (ai_config has no JSONB column).
6. **`LIVE_ARTIFACT_SCHEMA` is defined here (§6)** with `t_ms` canonical; 04/08 field-name
   contradictions (`t_idx`/`t0_idx`/`idx`, qa_pairs, highlights) are reconciled to it.
7. **`response_schema` on a multimodal Gemini call is an early smoke-test gate** (18), with a
   specified degrade path — not a runtime hope.
8. **The AUDIO half is gated on the live-event foundation phase** (tables/models/worker/script
   created + wired) — the TEXT half ships independently first.

Everything deferred to build sequencing, acceptance gates, and the confirmed-gap fix checklist
lives in **18-BUILD-READINESS.md**.

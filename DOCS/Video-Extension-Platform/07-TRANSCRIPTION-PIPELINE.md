# 07 — Transcription Pipeline

**Primary path: Gemini whole-file (§0). Fallback + live pane: local Whisper (§1+).**

## 0. Primary — Gemini whole-file transcription + structuring (adopted 2026-07-06)

This automates **Dikshant's proven manual workflow**: record the whole call as one audio file,
hand it to Gemini, get a full structured transcript back (what he did by pasting the recording
into the Gemini app's canvas mode). It is the primary engine for the **shipped deliverable** and
replaces both the local "final ASR pass" (§3 below) and most of the multi-stage LLM structuring
(08) with one multimodal call.

**Why this is the right architecture (not just convenient):**
- **Already wired.** Gemini is an existing provider: `GEMINI_API_KEY` (`app/config.py:47`),
  `google-genai>=1.0,<2` (`requirements.txt:53`), and a Gemini branch in `app/llm.py` using
  `GenerateContentConfig` + `response_mime_type` + `system_instruction` (ops audit). No new SDK.
- **One request does transcription AND structuring AND slide alignment.** Gemini is multimodal and
  long-context (1M+ tokens; an hour of audio is trivial): send the whole `audio.webm` **plus the
  captured slide JPEGs** and a structured-output schema, and it returns the transcript, speaker-
  attributed sections, Q&A pairs, metrics, and which slide was on screen when — the API equivalent
  of the app's canvas output. Collapses 07-final + 08-S1..S9 into 1–2 calls.
- **Kills the chunk-boundary word-loss problem by construction.** Whole-file transcription has no
  chunks to stitch — the concern Dikshant raised two turns ago simply cannot occur here.
- **No GPU, seconds not minutes, directly answers "Whisper is slow"** — we don't use Whisper for
  the deliverable at all.

**Flow** (replaces §3 final-ASR + 08 for the primary path):
```
process_event:
  finalize_audio: concat session chunks → audio.webm → MinIO
  gemini_transcribe_structure:
     upload audio.webm (+ visible slide JPEGs) via google-genai Files API
     one structured multimodal call (response schema = live_artifacts shape, 04 §2):
        {transcript_segments[], speakers[], sections[], qa_pairs[], metrics[], highlights[],
         slide_alignment[]}
     >~90 min audio → 2–3 GENEROUSLY OVERLAPPING large windows + deterministic merge
        (overlap ≥ 60 s, dedup on segment text — NOT small chunks, so no word loss)
     write source='final' segments + populate live_artifacts (skip S1..S9 unless a stage is re-run)
  exec-summary/so-what stage (08 S7) may still run on the structuring profile for tone control
```

**Model routing** — the existing `event_structuring` profile (08 §2), default
`gemini:gemini-2.5-flash`; `gemini:gemini-2.5-pro` for flagship accounts / hardest calls. Swappable
per call via AI Settings like every other profile — zero restart.

**Cost & caveats (be honest with the user):**
- **Metered API, not the app subscription.** The app run was on Dikshant's personal subscription
  (felt flat/free); the backend must use the **Gemini API**, which bills per token, and cannot
  drive the personal app (against-terms/fragile — same finding as [[llm-subscription-vs-api-and-model-split]]).
  Still cheap: **≈ $0.10–0.50 per 1-hour call** (Flash vs Pro; audio ≈ 32 tokens/s → ~115k input
  tokens/hour) — **verify current Gemini audio pricing at build time**, don't hardcode a promise.
- **Post-call cloud dependency only.** Transcription is after the call, so an internet outage
  **delays** processing, never loses data (audio recorded locally first). Far safer than a live
  cloud dependency.
- **Audio egress to Google** — fine for public earnings webcasts (02 §8). For `medical_congress`
  or `embargo_at`-set events, route to the **local Whisper fallback** (§1) so audio never leaves
  the box. Engine choice is per-event (`live_events.config.asr_engine`).
- **Structured-output reliability** — use `response_mime_type=application/json` + a response schema
  (Gemini supports it; the platform's Gemini path already sets these); pydantic-validate + one
  repair retry, then fail visibly (never silent partial). Same discipline as 08 §5.

**Local Whisper (§1 onward) is retained for exactly two jobs:** (a) the **offline / no-egress
fallback** engine for the final transcript, and (b) the **optional live-transcript pane** during
the call. The shipped transcript comes from Gemini whenever the engine is `gemini`.

> **Open decision (15 §2):** live pane = **A** keep a lightweight local `small.en` live transcript
> for follow-along/confidence (matches the original left-pane vision), or **B** drop live text and
> show only the slide reel + audio meter during the call (closest to the proven batch workflow).
> Default assumed: **A** (cheap, non-critical, the deliverable still comes from Gemini).

---

## 1. Local Whisper — live pane + offline/no-egress fallback

Used for the live Studio pane and whenever the engine is `faster_whisper` (offline, or
egress-restricted events). NOT the primary deliverable path when Gemini is available.

### 1.0 Design: fast-live + accurate-final (local engine)

| Pass | When | Model (default) | Purpose |
|---|---|---|---|
| **Live** | during the call, per chunk-group | faster-whisper `small.en` int8 (CPU) | ≤ 12 s-lag transcript for the Studio left pane |
| **Final** | post-call, whole audio | faster-whisper `distil-large-v3` int8 (CPU); `large-v3` if GPU ever appears | canonical transcript the artifact/LLM stages consume |

Live segments stay in `live_transcript_segments` with `source='live'`; the final pass writes
`source='final'` rows and everything downstream reads only `final`. This decouples "fast enough
to watch" from "good enough to publish".

**Engine choice (ADR-004):** local **faster-whisper** (CTranslate2) — keyless and $0/call,
consistent with the platform's local-Ollama pivot after the metered-embeddings outage
(01-audit §10.2). The engine is behind a small interface so a cloud streaming ASR (Deepgram
nova-class, OpenAI transcription) can be flipped on via config for quality/latency escalation:

```python
class AsrEngine(Protocol):
    def warm(self) -> None: ...
    def transcribe_window(self, pcm: np.ndarray, prompt: str) -> list[Segment]: ...
    def transcribe_file(self, wav_path: str) -> list[Segment]: ...
# NOTE: model/engine selection is AUTHORITATIVELY specified in 17-MODEL-PROVIDER-SWITCHING.md.
# 17 supersedes this sketch: the PRIMARY transcription engine is chosen in the transcription_configs
# registry {gemini | openai | groq | faster_whisper} (default 'gemini'), resolved per call by
# app/live/transcription.py::resolve_transcription_engine. This local AsrEngine Protocol is the
# LOCAL-engine family used for the live pane + offline/no-egress fallback. 'gemini' is a first-class
# ENGINE value (not in this local registry) — do NOT default the engine to faster_whisper.
```

### 1.1 No words are lost at chunk boundaries — a design guarantee (asked by Dikshant, 2026-07-06)

The worry: "if it transcribes in 10-second chunks, the last word of chunk 1 and the first word of
chunk 2 get cut." That failure mode belongs to systems that record chunks as **separate audio
files** and transcribe each independently. This design does neither, at three layers:

1. **Chunks are transport packets, not recordings.** ONE continuous `MediaRecorder` runs for the
   whole call; `.start(5000)` merely slices the single continuous WebM stream into 5 s packets
   for upload (06 §2). The server writes them, in order, into a **rolling ffmpeg decoder**
   (§2 below), reconstructing one unbroken PCM stream — chunk N ends on the exact audio sample
   chunk N+1 begins. There is no boundary in the audio at all.
2. **Transcription windows are cut at silences, not at chunk edges.** The live loop buffers the
   continuous PCM and only closes a window when silero-VAD detects a natural pause (or 12 s max,
   still on the continuous buffer). A word spanning a 5 s upload boundary is decoded whole because
   the decoder never saw a boundary. Additionally, each window is primed with the last 120
   characters of the previous transcript (`initial_prompt`), keeping sentence continuity.
3. **The final pass has no windows at all.** Post-call, the entire concatenated audio is
   re-transcribed as one file (§3) — the transcript that ships has zero internal seams. The live
   pass only feeds the Studio display.

If a chunk is genuinely *lost in transport* (network hole that the retry buffer couldn't repair),
the gap is explicit — `live_audio_chunks` hole detection marks it and the recovery upload (05 §2)
can fill it — a visible marked gap, never silent word loss.

### 1.2 Engine landscape — which speech-to-text model, and why (evaluated 2026-07)

Direct answers to "which model is best / is there a Microsoft open-source one / can Gemini or
DeepSeek do it":

| Option | What it is | CPU-only box? | Cost | Verdict |
|---|---|---|---|---|
| **Whisper (OpenAI, open-source MIT) via faster-whisper** | de-facto standard open STT; CTranslate2 int8 runs well on CPU | ✅ | **$0** | **Chosen** — live pass `small.en` |
| **distil-whisper `distil-large-v3`** (open source) | distilled large-v3: ~2× faster, near-same English WER | ✅ | $0 | **Chosen** — final pass |
| NVIDIA Parakeet / Canary (open source) | top WER on leaderboards | ⚠️ GPU-oriented; weak CPU story | $0 | No — needs the GPU we don't have |
| Vosk / Kaldi family | lightweight classic ASR | ✅ | $0 | No — clearly worse on pharma vocabulary |
| **Microsoft** | no competitive open-source STT exists; Azure Speech is a **paid cloud API**; Phi-4-multimodal can transcribe but is heavy and not better than Whisper for STT | ❌/cloud | metered | No (answers the "Microsoft open source?" question: there isn't one worth using here) |
| **Gemini API (audio input)** | multimodal long-context: transcribes uploaded audio **and** structures it in one call; `GEMINI_API_KEY` + `google-genai` already wired | cloud | metered, ≈$0.10–0.50/call | **PRIMARY** (§0) — Dikshant's proven workflow; does transcription + structuring together; whole-file so no chunk seams |
| Groq (whisper-large-v3-turbo) | same Whisper model on Groq LPU, ~200× realtime | cloud | ~$0.02–0.04/call-hour + key | Optional fast cloud fallback for the **final** transcript if egress to Google is unwanted but speed is (still Whisper) |
| **DeepSeek** | **text-only LLM — has NO speech model; cannot transcribe audio at all** | — | — | Not applicable to ASR. Its cost-effectiveness is used for **text-structuring** (08 §2) when Gemini isn't doing the structuring pass |
| Deepgram / AssemblyAI / OpenAI streaming | commercial streaming ASR, best live latency | cloud | ~$0.25–0.45 per call-hour + key | Live-streaming escalation path (§8), off by default |

**Division of labor:** Gemini (primary) does audio→transcript→structure in one multimodal call
(≈$0.10–0.50/call); local Whisper (free, keyless) covers the offline/no-egress fallback and the
optional live pane. Groq is the "still-Whisper, still-fast, low-egress-cost" middle option for the
final pass. DeepSeek stays in the text-structuring role when Gemini isn't structuring.

## 2. Live pass — the per-session transcriber loop

One Celery task per session on queue `live` (started at Go-Live, `SETNX` lock, `acks_late`,
time-limit override soft 7200 s):

```
session_transcriber(sid):
  model = get_warm_model(settings.live_asr_model_live)      # module-level singleton per worker proc
  ffmpeg = spawn('ffmpeg -i pipe:0 -f s16le -ac 1 -ar 16000 pipe:1')   # rolling webm→pcm decoder
  reorder = {}; next = 0; pcm_buf = RingBuffer(30s)
  loop:
    seq = BRPOP live:{sid}:chunks (timeout 5s)
    if seq is None: check end/stall conditions; continue
    reorder[seq] = read(live_media/{…}/chunks/{seq}.webm)
    while next in reorder:                                   # strict order into the decoder
        ffmpeg.stdin.write(reorder.pop(next)); next += 1
    pcm_buf.append(ffmpeg.stdout.read_available())
    if silero_vad.speech_endpoint(pcm_buf) or pcm_buf.duration >= 12s:
        window = pcm_buf.cut_at_endpoint()                   # 6–12 s of audio ending at a pause
        segs = model.transcribe_window(window, prompt=last_120_chars + DOMAIN_PROMPT)
        INSERT live_transcript_segments(source='live', idx++, t0/t1 from stream position)
        HSET live:{sid}:state transcribed_seq / lag_ms
  on end-signal: drain remaining buffer, final flush, mark chunks transcribed, exit 0
```

Key points:
- **VAD-endpointed windows** (silero-vad, ~1 MB model, CPU-trivial) — cutting at pauses instead of
  fixed 5 s boundaries removes mid-word truncation, the main quality killer for chunked Whisper.
- **Context prompt** = trailing 120 chars of prior transcript + a domain seed (see §5) —
  Whisper's `initial_prompt` biases drug/company names correctly.
- **Idempotency:** segment `idx` unique per (session, source); loop restart re-derives `next` from
  `live_audio_chunks.transcribed`.
- **Auto-degrade:** if `lag_ms > 90_000` for 3 consecutive windows, swap to `tiny.en`/`base.en`
  and set health LED amber (03 §6). Audio is still stored — the final pass repairs quality.

### Latency budget (target ≤ 12 s p95)

| Stage | p50 | p95 |
|---|---|---|
| chunk record (timeslice) | 2.5 s | 5 s |
| upload + accept | 0.3 s | 1.5 s |
| queue → decode → VAD wait for endpoint | 2 s | 4 s |
| `small.en` int8 transcribe 8 s window (8-core CPU) | 1 s | 2.5 s |
| poll pickup (2.5 s interval) | 1.2 s | 2.5 s |
| **Total** | **~7 s** | **~12 s** |

## 3. Final pass

`process_event` step `final_asr`: concat chunks → `audio.webm` → ffmpeg → 16 kHz mono wav →
`model.transcribe_file()` with `word_timestamps=True`, beam 5, `condition_on_previous_text=True`,
same domain prompt. Output segments (typically 400–900 for an hour) → `source='final'` rows with
`section=NULL` (filled by structuring). Wav deleted immediately after (04 §7).
CPU time: `distil-large-v3` int8 ≈ 10–20 min per audio-hour on the prod box class; an
acceptable-quality fallback is `medium.en` (~8–12 min). Progress reported per decoded minute
(05 §3 processing endpoint).

## 4. Speaker attribution strategy

MVP does **not** run acoustic diarization (pyannote pulls torch-audio + HF auth and is the least
reliable piece on CPU). Earnings calls are self-labelling: the operator announces every speaker
("Our next question comes from X at Firm Y"), and prepared remarks follow a known cast (CEO/CFO/IR).
So: **text-based attribution in the LLM structuring stage** (08 §3 stage S3) assigns
`speaker` to final segments — empirically strong on earnings-call transcripts, and reviewable in
the edit screen. Acoustic diarization is a Phase-3 upgrade slot behind the same
`speaker` column (14-ADR-004 consequences).

## 5. Domain vocabulary priming

`DOMAIN_PROMPT` is assembled per event: company + ticker + known asset names for the event's
`feed_keys` pulled from the existing keyword/asset config (the BC string rules give BC_HRP 218
asset rules today — memory `bc-string-robustness-audit`), truncated to ~200 tokens. This is the
cheapest, highest-yield ASR fix for pharma vocabulary ("Enhertu", "datopotamab deruxtecan",
"T-DXd") and costs nothing at inference.

## 6. Model/config matrix

| Config key (`app/config.py`) | Default | Notes |
|---|---|---|
| `live_asr_engine` | **`gemini`** (PRIMARY engine — 17 §12.1; `faster_whisper` is the terminal fallback, not the default) | primary engine ∈ {gemini, openai, groq, faster_whisper}; `openai`/`deepgram` streaming pluggable later |
| `live_asr_model_live` | `small.en` | ~460 MB int8; realtime ×4-8 on 8-core CPU |
| `live_asr_model_final` | `distil-large-v3` | ~750 MB int8; near-large-v3 WER on EN |
| `live_asr_compute_type` | `int8` | `float16` if GPU |
| `live_asr_device` | `cpu` | `cuda` if present (12-deployment §7 GPU note) |

Model files cache in the `live_worker` volume (`~/.cache/huggingface`) — first run downloads
(~1.2 GB total), subsequent starts are instant; bake into the image later if cold-start matters.

## 7. Quality yardsticks & acceptance

- Golden-clip harness (16-testing §4): 3 × 5-min excerpts of real earnings calls with hand-checked
  reference transcripts. Acceptance: **final pass WER ≤ 8 %**, live pass WER ≤ 15 %, proper-noun
  recall (asset/company list) ≥ 90 % on final.
- Numbers matter more than words here: the harness scores digit/percent tokens separately —
  guidance figures must survive ("$2.4 billion", "14%").

## 8. Cloud escalation path (documented, off by default)

If CPU live quality/lag disappoints: Deepgram or OpenAI streaming ASR behind `AsrEngine` —
~$0.25–0.45 per call-hour, adds an API key + egress of call audio (compliance note in 02 §8).
Decision recorded as ADR-004-alt; flip = config change, no schema change.

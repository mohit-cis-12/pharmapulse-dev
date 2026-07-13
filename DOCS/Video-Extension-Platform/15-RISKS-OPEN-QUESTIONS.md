# 15 — Risks & Open Questions

## 1. Risk register

| # | Risk | Likelihood / Impact | Mitigation (built into the design) |
|---|---|---|---|
| R1 | **Silent audio capture** — analyst shares screen without system/tab audio; an hour records nothing | High / Critical | Pre-flight audio-meter gate blocks arming; 30 s runtime silence → red LED + toast (02 §4-B, 06 §5) |
| R2 | **Live ASR can't keep realtime on CPU** while the crawl/enrich stack is busy | Medium / Medium | small.en int8 is ×4–8 realtime; dedicated `live_worker` container; auto-degrade to tiny.en; worst case = transcript arrives post-call only (audio never lost) (07 §2) |
| R3 | **Slide detector misses/spams** on animated decks, embedded video, speaker-cam layouts | Medium / Medium | stability window + motion mode + rate cap + manual 📸 + review-time hide (06 §3); detector failure never affects audio |
| R4 | **Disk fill** (the 81 GB precedent) | Medium / High | Go-Live disk gate, janitor, video-off default, budget alert at 80 % (12 §5) |
| R5 | **Browser tab throttled/closed mid-call** | Medium / High | visible-tab guidance, beforeunload guard, IndexedDB ring buffer, resumable session, local full-audio fallback + `/recover` (06 §2, 03 §6) |
| R6 | **Whisper mis-transcribes drug names/figures** | Medium / High for credibility | domain-prompt priming from asset vocab, digit-aware QA harness, review screen before ship (07 §5,§7) |
| R7 | **LLM structuring hallucinates Q&A/metrics** | Medium / High | extraction-only prompts with faithful-condensation rules + verbatim quotes + `t_ms` timestamp anchors; JSON schema validation (17 §6); human review is mandatory before ship (08 §3,§5; 02 §7-UX-3) |
| R8 | **Ship marked duplicate of a pre-existing wire PR** about the same call | Low-Med / Medium | ship-time cluster check + primary-swap option (09 §5); worst case item still visible inside the cluster |
| R9 | **`enrich_tasks.py` regression** from the manual_ship change breaks organic ingestion | Low / Critical | kwarg default keeps path byte-identical; regression test asserts identical behavior with flag off (09 §3, 13 PR-slicing note) |
| R10 | **Docker/WSL blocked by Seqrite again** — whole stack down | Low / Critical (platform-wide, not Live-specific) | documented symptom + watchdog (12 §6) |
| R11 | **Congress sessions legally/contractually non-recordable** | Medium / Medium (congress use-case only) | per-type consent notice, slide-capture default-off for `medical_congress`, `embargo_at` support (02 §8) |
| R12 | **Cloudflare tunnel outage mid-call** | Low / Medium | local buffering + recovery upload (03 §6) |
| R13 | **Scope creep into a video platform** (playback, editing, clipping) | Medium / Medium | MVP stores video optionally and renders nothing from it; artifacts are text+slides — the feed is the product (02 §6 non-goals) |

## 2. Open questions — status after Dikshant's answers (2026-07-06)

### Answered ✅

| # | Question | Answer (2026-07-06) | Effect on docs |
|---|---|---|---|
| Q1 | "Recall" pane meaning | Mispronunciation — no Recall.ai intent. **Recall-reel design stands**; question dropped | none (design as specced) |
| Q2 (part) | Own system vs third-party service | **Our own system**, an extension of the current production platform, hosted on this device | Confirms ADR-001/ADR-003 |
| Q3 | GPU on prod box? | **No good GPU** | CPU defaults locked (07 §6, 12 §7 stays a future note) |
| Q4 | Live lag tolerance | **10–12 s is fine** — but with an explicit requirement: no words lost between chunks | ADR-002/004 stand; boundary guarantee elevated to 07 §1.1 |
| Q7 | Video retention / clipping | **No clipping needed** — this is data capture + transcription only | keep_video stays OFF; R13 scope confirmed |
| Q8 | Multi-user | **Yes** — teammates log in with their own user ID/password; this device hosts the platform | Existing JWT/RBAC plan stands (section key `liveevents`, perms `live.manage`/`live.ship`); 2-concurrent-session ceiling noted 11 §7 |
| Q9 | Priority of event types | **Earnings calls first** — most important | Phases 0–2 optimize the earnings path; congress mode stays Phase 3 |
| Q10 | Naming | Brand around **CI Scientists** → product name **"CI Scientists Live"** (video extension / earnings-call capture) | Applied across docs; internal code names unchanged (`live_*`) |
| — | ASR model choice ("which STT model? Microsoft open source? Gemini? DeepSeek?") | Answered in **07 §1.2** engine landscape: no viable Microsoft open-source STT; **DeepSeek has no speech model** (stays in text-structuring role) | 07 §1.2 |
| — | "Whisper is very slow" (GPU-less box) | Correct for the big local model. Live pane on CPU is fine (small.en ≈ 3–5× realtime; lag is set by chunking, not the model). The slow part is the local final pass — replaced by the Gemini decision below | 07 §0–1 |
| — | **"Can we use my Gemini whole-file workflow?"** (record call → Gemini transcribes the whole thing, canvas mode) | **YES — adopted as the PRIMARY engine.** Automates his proven manual process; one multimodal Gemini call does transcription + structuring + slide alignment; already wired (`GEMINI_API_KEY`, `google-genai`); whole-file ⇒ **the chunk-boundary word-loss worry is gone by construction**; no GPU. Local Whisper demoted to offline/no-egress fallback + optional live pane. Cost ≈ $0.10–0.50/call (metered API, **not** the app subscription — backend can't use the app; [[llm-subscription-vs-api-and-model-split]]) | 07 §0, ADR-004 (revised), 08 note, 00 |

### Still open ❓

| # | Question | Default assumed | Changes what |
|---|---|---|---|
| **Q-LIVE** | **Live pane during the call:** (A) keep a lightweight local `small.en` live transcript for follow-along/confidence, or (B) drop live text and show only slide reel + audio meter (closest to the proven batch-Gemini workflow)? Either way the shipped transcript is Gemini's. | **A** (cheap, non-critical) | 07 §0, 06, 10 §3 Studio scope; B removes the live transcriber loop from Phase 1 |
| Q2 (detail) | Which *meeting* platforms carry the calls in practice — IR webcast pages in the browser, Zoom app, Webex, Teams? (Only affects how much polish the screen+system-audio path gets vs tab-share.) | Mostly browser webcasts + some Zoom app | 06 §1 guidance ordering, pre-flight defaults |
| Q5 | Should a shipped call **auto-offer an alert** (pending-review) like organic high-materiality items, or stay feed-only until manually alerted? | Auto-offer (reuses `_maybe_create_realtime_alert`) | 09 §4 |
| Q6 | *(RESOLVED by 17 §3.1)* Exec-summary is now its own **switchable** profile `event_exec_summary` with a **cost-conscious default** (`gemini:gemini-2.5-flash`) — one click switches it to Anthropic Haiku/Opus for tone. Both your "cheap by default" and "separately controllable" are honored; nothing to decide unless you want a different default. | Gemini-flash default, switchable | 17 §3.1 |

## 3. Assumptions to validate in Phase 1 (measure, don't debate)

1. small.en int8 sustains realtime on the prod box **while the normal pipeline runs** (07 §2 —
   measure lag_p95 during a staged replay with crawlers active).
2. dHash thresholds (12/4, 2 s stability) hit ≥95 % slide recall on 3 real decks (16 §3 corpus).
3. distil-large-v3 post-pass ≤ 20 min/hour on this CPU (else drop to medium.en or raise Q3).
4. DeepSeek JSON reliability across S1–S6 at transcript scale (else Ollama fallback quality check,
   or route bulk to Haiku).
5. Chunked webm continuation decodes cleanly through the rolling ffmpeg pipe across
   pause/resume (else fall back to per-chunk standalone recording — restart MediaRecorder per
   5 s slice; slightly worse boundaries, VAD hides most of it).

# 16 — Testing Plan

House conventions honored: E2E tests are **standalone node scripts** in `tests/_auto/*.mjs`
(Playwright-driven, screenshots into `shots/`, orchestrated by `qa-sweep.mjs`) — memory
`e2e-suite-quirks` + agent audit of `tests/_auto/`. Backend unit tests: pytest in
`pharma_ci/tests/` where they exist.

## 1. The core problem: testing "live" without a live call

**Replay harness** — the workhorse for every phase:
a Playwright script opens a second tab playing a recorded earnings call (local mp4 via a tiny
static server, or a YouTube IR-replay URL), opens the Studio in the first tab, and drives
Go-Live → share-that-tab → N minutes → End. Deterministic, repeatable, CI-able on the dev box.

**Fixture corpus to collect once (staging box, ~1 evening):**
1. `fixtures/earnings-60min.mp4` — a full real earnings webcast replay (audio + slide deck).
2. `fixtures/slides-synthetic.mp4` — generated deck video: 30 slides × 20 s, with 3 animated
   transitions, one embedded 60 s video segment, one speaker-cam overlay — the detector torture
   reel (build with ffmpeg from PNGs).
3. `fixtures/golden-5min-{a,b,c}.wav` + hand-corrected reference transcripts (07 §7) — include
   dense numbers/guidance and pharma asset names.
4. `fixtures/transcript-1h.json` — a finalized segment set for structuring-stage tests without
   running ASR.

## 2. Per-layer tests

### Unit — backend (`pharma_ci/tests/live/`)
- chunk accept: idempotent seq replay, gap handling, closed-session 409
- reorder buffer: out-of-order seqs → in-order ffmpeg writes; hole timeout
- sidecar builder: events+artifact+slides → `EventCaptureSidecar` (incl. hidden/starred rules)
- ship: URL identity, attach rows (`routing_basis='manual'`), idempotent re-invoke,
  **enrich byte-identity when `manual_ship=False`** (R9 regression guard — golden-output diff)
- materiality: `earnings_call` weight → expected score bands
- janitor: retention matrix from 04 §7 against a synthetic MinIO/dir tree
- catalyst sync: create/update/cancel upsert + supersede

### Unit — frontend (vitest or plain node where practical)
- `slideDetector.ts` against frame-sequence fixtures decoded from `slides-synthetic.mp4`
  (extract frames to PNGs at build time): assert capture set ≈ expected slide boundaries,
  zero captures during the animated/video spans, recall ≥ 95 % (R3/assumption 2)
- uploader: backoff/retry, ring-buffer eviction, resume-from-next_seq
- dHash implementation cross-checked against Pillow reference hashes (client/server agree)

### ASR quality harness (`pharma_ci/scripts/live_asr_bench.py`)
Runs golden clips through live-windowed and file modes; reports WER, proper-noun recall
(asset/company list), digit-token accuracy; asserts 07 §7 thresholds. Run on the prod box class
before Phase-1 exit; re-run on any model/config change.

### Structuring stage tests
`transcript-1h.json` → each stage prompt → pydantic-validate + semantic assertions
(qa_pairs count within ±2 of hand count; every metric has a quote containing its value; section
boundaries cover 100 % of segments). Live-LLM tests are opt-in (env-gated) so CI stays keyless;
a recorded-response mode replays cached LLM outputs for deterministic assembly tests.

## 3. E2E scripts (`tests/_auto/`)

| Script | Flow | Asserts |
|---|---|---|
| `live-events-crud.mjs` | API probe: create/list/patch/cancel event | catalyst row exists; RBAC: non-visible indication → 403/filtered |
| `live-studio-replay.mjs` | replay harness, 10 min of `earnings-60min.mp4` | ≥1 segment within 15 s of first speech; segments monotonic; ≥ N slides; markers stored; End → closed |
| `live-resilience.mjs` | replay harness + kill page at min 3, reopen, resume; also `context.setOffline(true)` for 30 s | no seq holes after recovery; session single; transcript continuous |
| `live-process-review.mjs` | short replay → End → poll processing → artifact | all steps done; artifact has sections/qa/summary; PATCH edit persists; finalize locks |
| `live-ship-e2e.mjs` | finalize → ship to a **staging** feed | article visible in `GET /feed/{key}` with badge fields + sidecar; From/To window on call date includes it; `POST /articles/{id}/alert/skill` returns .docx; re-ship updates not duplicates |
| `live-health.mjs` | console card + `/live/health` during replay | lag/disk/heartbeat fields sane |

Register all in `qa-sweep.mjs`; screenshots of Studio/Review/feed-item into `shots/` (visual
diffing by eyeball, per current practice).

## 4. Load / soak

- **2-hour soak:** synthetic chunk-poster (node script, no browser) feeds a session at 5 s cadence
  while the normal beat schedule runs — watch lag_p95, worker RSS (model leak check), Redis list
  depth, disk growth ≈ prediction (03 §7).
- **Dual-session:** two synthetic sessions at concurrency 2 — lag stays bounded; third session
  queues with a clear "at capacity" error.

## 5. Pre-first-real-call checklist (manual, prod)

1. Named tunnel active (not quick) — URL stable through the call window.
2. Power settings: sleep disabled; Studio machine on AC.
3. Pre-flight passes with the *actual* webcast platform 10 min early (join early, share, meter
   moves, ASR green) — then Stop and re-arm for the real start.
4. Disk gauge < 50 %; live_worker heartbeat green; Flower shows empty `live` queue.
5. Fallback ready: OS-level recorder (or phone) as belt-and-braces for call #1 only.
6. After ship: verify item in feed + .docx + no duplicate cluster surprises; file findings back
   into 15 §3 assumptions.

## 6. What we deliberately do not test-automate

Real third-party meeting apps (Zoom/Webex UI changes — manual matrix once per quarter), Cloudflare
edge behavior (covered by resilience test's offline simulation), long-term retention (janitor
unit matrix suffices), Electron capture path (unsupported for capture in v1 — 06 §1).

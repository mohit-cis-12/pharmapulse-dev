# 06 — Capture Pipeline (browser side)

Everything in this doc runs in the analyst's browser (`src/live/capture/`). Design goal: **after
Start, capture must survive an hour untouched** — every fallible piece has a fallback and a
visible health LED.

## 1. Acquiring the media

```ts
const stream = await navigator.mediaDevices.getDisplayMedia({
  video: { frameRate: { ideal: 5, max: 10 }, width: { max: 1920 }, height: { max: 1080 } },
  audio: { echoCancellation: false, noiseSuppression: false, autoGainControl: false,
           channelCount: 1 },
  // Chromium hints:
  selfBrowserSurface: 'exclude', systemAudio: 'include',
  preferCurrentTab: false, surfaceSwitching: 'include',
});
```

| Scenario | Guidance shown in pre-flight |
|---|---|
| Webcast plays in a **browser tab** (most IR webcasts, Zoom web client) | Share **that tab** + "Also share tab audio" → cleanest audio, no room noise |
| Meeting runs in a **native app** (Zoom/Webex client) | Share **entire screen** and tick **"Also share system audio"** (Chrome/Edge on Windows support system-audio loopback) |
| No shareable audio (rare) | **Device audio only — there is NO microphone fallback.** Capture is `getDisplayMedia` (tab/system loopback); `getUserMedia` is deliberately never used anywhere in the app, so a mic track cannot enter the pipeline. If the shared surface carries no audio the Studio errors before recording; if it carries a silent track the pre-flight level check warns the analyst. Do not add a mic path. |

Electron note: the desktop shell must implement
`session.setDisplayMediaRequestHandler` with `desktopCapturer` for `getDisplayMedia` to work; the
**recommended runtime for capture v1 is plain Chrome/Edge** against the served SPA (ADR-001).

**Pre-flight gate (02 §4-B):** an `AnalyserNode` on the audio track must register level > threshold
within 5 s; a 2 s probe chunk goes through `POST /live/sessions/{sid}/preflight` to prove the ASR
loop end-to-end before the Start button arms.

## 2. Audio chunking

```
AudioTrack ──► MediaRecorder(stream_audioOnly, { mimeType: 'audio/webm;codecs=opus',
                                                 audioBitsPerSecond: 24_000 })
             .start(5000)                       // timeslice = 5 s
  ondataavailable(e) → enqueue({seq: n++, blob: e.data, clientTs: performance.now() - t0})
```

- **Why one continuous MediaRecorder + timeslice** (not restart-per-chunk): chunk 0 carries the
  WebM/EBML header; subsequent chunks are continuation clusters. The server-side transcriber
  therefore decodes with a **rolling ffmpeg stdin pipe** (07 §2) rather than per-chunk files —
  chunks are appended in order, which the per-session loop guarantees.
- Uploader: serial queue, `fetch` with retry (250 ms → 8 s exponential backoff, jitter), 3
  in-flight max on catch-up. `X-Seq` + `X-Client-Ts` headers (05 §2).
- **Ring buffer:** every chunk also goes into IndexedDB (`live-buffer` store, capped 100 MB,
  evict-oldest-acked). Un-acked chunks survive reloads: on session resume, re-upload from
  `next_seq` returned by `POST /sessions`.
- **Belt-and-braces local copy:** a second MediaRecorder instance records the full session audio
  into an in-page blob (~15 MB/h). On `end`, discarded if server confirmed all seqs; on network
  death, offered as a download + `POST /recover` upload (03 §6).
- Optional **full video** (config.keep_video): third MediaRecorder with video at
  2.5 Mbps → uploaded post-call only (never on the live path).

## 3. Slide-change detection

Runs on the display-capture **video** track regardless of whether video is being recorded.

```
every 1000 ms:
  grab frame → drawImage to offscreen canvas 96×54 grayscale
  dHash64 = brightness-gradient hash (9×8 comparisons → 64 bits)
  d  = hamming(dHash64, lastStableHash)
  if d > ENTER_THRESHOLD (12):          // content changed
      candidate = dHash64; stableCount = 0
  else if candidate && hamming(dHash64, candidate) <= EXIT_THRESHOLD (4):
      if ++stableCount >= 2:            // stable ≥ 2 s → it's a new slide, not a transition
          captureFullRes()              // canvas at native track resolution → JPEG q0.85 ≤1280w
          lastStableHash = candidate; candidate = null
  else: candidate = dHash64; stableCount = 0   // still animating
```

Guards, in order:
1. **Near-dup suppression (client):** skip if hamming ≤ 4 vs any of the last 5 captured hashes
   (slide back-and-forth, presenter flipping back).
2. **Motion guard:** if > 25 consecutive seconds with `d > ENTER_THRESHOLD` (a video is playing
   inside the deck / speaker cam full-screen), enter *video mode*: capture at most 1 frame / 60 s
   until stability returns. LED shows "motion".
3. **Rate cap:** ≥ 8 s between auto-captures; hard cap 240 auto slides/session (config).
4. **Server near-dup check** repeats the hash test authoritatively (05 §2).
5. **📸 Manual capture** bypasses everything except size limits, `trigger='manual'`.

Tunables (all in `src/live/capture/constants.ts`, surfaced under an "advanced" pre-flight
accordion): sample rate 1 Hz, enter 12, exit 4, stability 2 s, jpeg quality 0.85, max width 1280.
Calibration procedure + fixtures: 16-testing §3.

**Why dHash over pixel-diff or SSIM:** robust to compression noise and webcam-corner overlays,
one 64-bit compare, no dependency; validated approach for slide segmentation. Presenter-webcam
overlays occupying < ~15 % of frame stay under the enter threshold at 96×54 — the SABCS/earnings
deck layouts this targets change the majority of pixels on a real slide flip.

## 4. Clocks

`t0 = performance.now()` at MediaRecorder start. Every chunk/slide/marker carries
`ts_ms = performance.now() - t0` — a single monotonic capture clock, immune to wall-clock skew.
The server maps `session.started_at + ts_ms` → absolute time when needed (artifact display).
Transcript `t0_ms/t1_ms` derive from decoded-audio position (chunk seq × 5000 + offset), the same
timeline by construction.

## 5. In-studio state machine

```
idle → preflight → armed → recording ⇄ degraded(reason) → ending → closed
                              │ tab closed / crash
                              ▼
                    (reopen event) → resume → recording
```
`degraded` reasons rendered as amber LEDs: `upload_backlog`, `asr_lag`, `motion_mode`,
`audio_silent` (30 s of level ≈ 0 → red + toast — the #1 real-world failure),
`permission_lost` (track `onended` → modal to re-share; recorder keeps buffering ≤ 60 s).

## 6. Browser support matrix

| Capability | Chrome/Edge (Windows) | Firefox | Safari |
|---|---|---|---|
| Tab share with tab audio | ✅ | ❌ (no audio) | ❌ |
| Screen share + system audio | ✅ | ❌ | ❌ |
| MediaRecorder opus/webm | ✅ | ✅ | partial |
| **Verdict** | **required** | unsupported | unsupported |

The Studio checks `navigator.userAgent` + capability-probes and refuses to arm outside
Chromium-family with a clear message. (The rest of the Live Events UI — calendar, review, ship —
works in any modern browser.)

## 7. What the client never does

- No transcription in the browser (no WASM whisper — CPU contention with the webcast player).
- No image diffing at full resolution (96×54 is enough for change detection; full-res only on
  capture).
- No dependence on the tab staying focused: detection + recording run in a `requestAnimationFrame`-
  independent `setInterval`; note that Chromium throttles timers in **hidden** tabs → the Studio
  tab must stay visible (not minimized). Pre-flight tells the analyst: *keep the Studio on one
  monitor, the webcast on the other* — or share the webcast tab and keep Studio focused; the
  captured tab does not need focus.
